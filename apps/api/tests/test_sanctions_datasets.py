"""Carga de las cuatro listas de sanciones con el servicio de conjuntos (F6b-1 · E5).

Descarga simulada con redirecciones a URL firmadas, hijo con límite de memoria, Postgres real,
el token público de la UE que caduca (403) y listas grandes dentro del tiempo y la memoria."""

import time
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import respx
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.datasets.reader import DbDatasets
from rastro_api.core.datasets.refresh import refresh
from rastro_api.db.base import get_engine
from rastro_api.db.dataset_models import Dataset
from tests.dataset_fixtures import deps, wipe_datasets
from tests.sanctions_fixtures import IDS, SIGNED, registry, serve, url_of


@pytest.fixture(autouse=True)
async def _wipe(clean: None) -> AsyncIterator[None]:
    await wipe_datasets()
    yield


def reader() -> DbDatasets:
    return DbDatasets(get_engine(), registry(), list(IDS), list(IDS))


async def row(dataset_id: str) -> Dataset:
    async with AsyncSession(get_engine()) as db:
        found = await db.get(Dataset, dataset_id)
        assert found is not None
        return found


async def load_all(tmp: Path, reg: object) -> None:
    with respx.mock() as mock:
        for dataset_id in IDS:
            serve(mock, reg, dataset_id)  # type: ignore[arg-type]
        for dataset_id in IDS:
            out = await refresh(deps(reg, tmp), dataset_id, package_on=True)  # type: ignore[arg-type]
            assert out.status == "ok", (dataset_id, out)


async def test_las_cuatro_listas_se_cargan_con_redirecciones_firmadas(tmp_path: Path) -> None:
    reg = registry()
    await load_all(tmp_path, reg)
    counts = {d: (await row(d)).records for d in IDS}
    assert counts == {
        "sanctions.eu_fsf": 3,
        "sanctions.ofac_sdn": 3,
        "sanctions.ofac_cons": 2,
        "sanctions.un_sc": 3,
    }
    st = await reader().status("sanctions.un_sc")
    assert st.ready and st.status == "idle" and not st.stale


async def test_busqueda_con_pg_trgm_y_filtro_de_tipo(tmp_path: Path) -> None:
    await load_all(tmp_path, registry())
    r = reader()
    hits = await r.search("sanctions.eu_fsf", "Pérez García, Ana", kind="person")
    assert [(h.key, h.score, h.name) for h in hits] == [("9001", 100, "ANA PEREZ GARCIA")]
    assert hits[0].data == {"program": "TST", "listed_at": "2022-03-02", "ref": "EU.9001.11"}
    assert await r.search("sanctions.eu_fsf", "Pérez García, Ana", kind="organization") == []
    cyr = await r.search("sanctions.un_sc", "Анна Перес", kind="person")
    assert [h.key for h in cyr] == ["600001"]  # por alias en otro alfabeto
    assert await r.search("sanctions.ofac_sdn", "Ana Peres Gomez", kind="person") == []


async def test_token_de_la_ue_caducado_deja_la_generacion_anterior(tmp_path: Path) -> None:
    reg = registry()
    await load_all(tmp_path, reg)
    before = await row("sanctions.eu_fsf")
    with respx.mock() as mock:
        serve(mock, reg, "sanctions.eu_fsf", status=403)
        out = await refresh(deps(reg, tmp_path), "sanctions.eu_fsf", package_on=True)
    assert out.status == "failed"
    after = await row("sanctions.eu_fsf")
    assert after.status == "failed" and after.generation == before.generation
    assert after.records == before.records and after.generation_at == before.generation_at
    assert after.last_error and "403" in after.last_error
    assert "dG9rZW4" not in after.last_error and "token" not in after.last_error  # sin la URL
    assert after.last_error.startswith("webgate.ec.europa.eu")
    hits = await reader().search("sanctions.eu_fsf", "Ana Perez Garcia")
    assert [h.key for h in hits] == ["9001"]  # los datos anteriores siguen sirviéndose
    st = await reader().status("sanctions.eu_fsf")
    assert st.status == "failed" and st.ready and st.last_error


@pytest.mark.parametrize(
    "dataset_id", ["sanctions.eu_fsf", "sanctions.ofac_sdn", "sanctions.un_sc"]
)
async def test_fichero_con_otra_estructura_falla_sin_tocar_lo_cargado(
    dataset_id: str, tmp_path: Path
) -> None:
    reg = registry()
    await load_all(tmp_path, reg)
    before = await row(dataset_id)
    with respx.mock() as mock:
        serve(mock, reg, dataset_id, b"<html><body>Pagina de error</body></html>")
        out = await refresh(deps(reg, tmp_path), dataset_id, package_on=True)
    assert out.status == "failed"
    after = await row(dataset_id)
    assert after.records == before.records and after.generation == before.generation
    assert "valor" not in (after.last_error or "").lower()


async def test_lista_con_dtd_es_rechazada(tmp_path: Path) -> None:
    reg = registry()
    bomb = b'<!DOCTYPE export [<!ENTITY a "aaaa">]><export><sanctionEntity logicalId="1"/></export>'
    with respx.mock() as mock:
        serve(mock, reg, "sanctions.eu_fsf", bomb)
        out = await refresh(deps(reg, tmp_path), "sanctions.eu_fsf", package_on=True)
    assert out.status == "failed"
    assert (await row("sanctions.eu_fsf")).generation_at is None


def big_eu(path: Path, n: int) -> None:
    with path.open("w", encoding="utf-8") as fh:
        fh.write('<?xml version="1.0"?><export xmlns="http://eu.europa.ec/fpi/fsd/export">')
        for i in range(n):
            fh.write(
                f'<sanctionEntity euReferenceNumber="EU.{i}" logicalId="{i + 1}">'
                f'<regulation entryIntoForceDate="2022-03-02" programme="P{i % 40}"/>'
                f'<subjectType code="{"person" if i % 2 else "enterprise"}"/>'
                f'<nameAlias wholeName="Nombre{i} Apellido{i}" nameLanguage="ES"/>'
                f'<nameAlias wholeName="Alias{i} Largo Inventado" nameLanguage="EN"/>'
                f'<nameAlias wholeName="Otro{i} Alias" nameLanguage="FR"/>'
                f'<birthdate birthdate="1970-01-01" city="{"x" * 120}"/>'
                f"<remark>{'texto de relleno ' * 25}</remark></sanctionEntity>"
            )
        fh.write("</export>")


async def test_lista_ue_grande_carga_en_menos_de_un_minuto(tmp_path: Path) -> None:
    """25.000 entradas (~25 MB, como la lista real de ~33 MB) con el límite de memoria del hijo."""
    reg = registry()
    path = tmp_path / "grande.xml"
    big_eu(path, 25_000)
    assert path.stat().st_size > 20_000_000
    with respx.mock() as mock:
        serve(mock, reg, "sanctions.eu_fsf", path)
        started = time.monotonic()
        out = await refresh(deps(reg, tmp_path), "sanctions.eu_fsf", package_on=True)
        elapsed = time.monotonic() - started
    assert out.status == "ok" and out.records == 25_000
    assert elapsed < 60, elapsed
    hits = await reader().search("sanctions.eu_fsf", "Nombre777 Apellido777", kind="person")
    assert "778" in {h.key for h in hits if h.score == 100}


async def test_urls_y_hosts_de_los_conjuntos(tmp_path: Path) -> None:
    reg = registry()
    assert url_of(reg, "sanctions.eu_fsf").endswith("?token=dG9rZW4tMjAxNw")
    for dataset_id in SIGNED:  # las URL firmadas son de otro host: solo se llega por redirección
        entry = reg.get(dataset_id)
        assert entry is not None and "signed" not in entry.spec.hosts[0]
