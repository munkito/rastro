"""Los transforms de sanciones contra Postgres, por el contexto del worker (F6b-1 · E5)."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import respx
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.datasets.refresh import refresh
from rastro_api.db.base import get_engine
from rastro_api.db.dataset_models import Dataset
from rastro_sdk import InEntity
from rastro_sdk.datasets import DatasetAccessError, DatasetNotReady
from rastro_sdk.loader import load_manifest
from rastro_sdk.transforms_loader import load_transforms
from rastro_worker.context import WorkerContext
from rastro_worker.transform_sources import dataset_parameters, datasets_for
from tests.dataset_fixtures import deps, wipe_datasets
from tests.sanctions_fixtures import IDS, registry, serve
from tests.transform_fixtures import ROOT


@pytest.fixture(autouse=True)
async def _wipe(clean: None) -> AsyncIterator[None]:
    await wipe_datasets()
    yield


def spec(tid: str) -> Any:
    return next(s for s in load_transforms(load_manifest(ROOT / "sanctions")) if s.id == tid)


class Run:
    """Resultado de un transform: entidades, avisos del log y el lector de conjuntos."""

    def __init__(self, out: list[Any], events: list[dict[str, Any]], reader: Any) -> None:
        self.out, self.reader = out, reader
        self.warnings = [e["message"] for e in events if e.get("level") == "warning"]

    def __iter__(self) -> Any:
        return iter(self.out)


async def run(tid: str, type_id: str, value: str, *, settings: dict[str, Any] | None = None) -> Run:
    s = spec(tid)
    async with AsyncSession(get_engine()) as db:
        reader = await datasets_for(db, registry(), s)
    events: list[dict[str, Any]] = []

    async def publish(event: dict[str, object]) -> None:
        events.append(event)

    ctx = WorkerContext(
        limit=50, settings={**s.settings_defaults(), **(settings or {})}, api_key=None,
        http=None, keep_evidence=False, publish=publish, job_id="j", datasets=reader,
        contact_email=None,
    )  # fmt: skip
    out = list(await s.func(InEntity(type_id, value, {}, "e1"), ctx))
    await ctx.flush()
    return Run(out, events, reader)


async def load(tmp: Path, only: tuple[str, ...] = IDS) -> None:
    reg = registry()
    with respx.mock() as mock:
        for dataset_id in only:
            serve(mock, reg, dataset_id)
        for dataset_id in only:
            assert (await refresh(deps(reg, tmp), dataset_id, package_on=True)).status == "ok"


PERSON = "sanctions.lists.person"
ORG = "sanctions.lists.organization"


async def test_persona_encuentra_en_las_tres_listas_y_la_procedencia_lleva_la_fecha(
    tmp_path: Path,
) -> None:
    await load(tmp_path)
    res = await run(PERSON, "rastro.Person", "Pérez García, Ana")
    out = res.out
    assert [(e.properties["list"], e.properties["score"]) for e in out] == [
        ("OFAC SDN", 100),
        ("ONU", 100),
        ("UE", 100),
    ]
    assert all(e.type_id == "rastro.SanctionsEntry" for e in out)
    assert all(e.link_label == "posible coincidencia (100)" for e in out)
    when = dataset_parameters(res.reader)["dataset_generation_at"]
    assert datetime.fromisoformat(when).tzinfo is not None


async def test_persona_contra_entidad_nunca_coincide(tmp_path: Path) -> None:
    await load(tmp_path)
    assert (await run(PERSON, "rastro.Person", "Zorvak Trading LLC")).out == []
    assert (await run(ORG, "rastro.Organization", "Ana Perez Garcia")).out == []
    out = (await run(ORG, "rastro.Company", "Calderbank")).out
    assert [e.value for e in out] == ["OFAC SDN · CALDERBANK"]


async def test_alias_en_otro_alfabeto_y_umbral(tmp_path: Path) -> None:
    await load(tmp_path)
    out = (await run(PERSON, "rastro.Person", "Анна Перес")).out
    assert "ONU" in {e.properties["list"] for e in out}
    assert (await run(PERSON, "rastro.Person", "Ana Peres Gomez")).out == []
    with pytest.raises(Exception, match="entre 60 y 100"):
        await run(PERSON, "rastro.Person", "Ana", settings={"min_score": 50})
    assert (await run(PERSON, "rastro.Person", "Ana Perez Garza", settings={"min_score": 60})).out


async def test_sin_ninguna_lista_descargada_falla_con_mensaje() -> None:
    with pytest.raises(DatasetNotReady, match="aún no se ha descargado"):
        await run(PERSON, "rastro.Person", "Ana Perez Garcia")


async def test_con_la_ue_caducada_sigue_con_los_datos_anteriores_y_avisa(tmp_path: Path) -> None:
    await load(tmp_path)
    reg = registry()
    with respx.mock() as mock:
        serve(mock, reg, "sanctions.eu_fsf", status=403)
        assert (await refresh(deps(reg, tmp_path), "sanctions.eu_fsf", package_on=True)).status == (
            "failed"
        )
    res = await run(PERSON, "rastro.Person", "Ana Perez Garcia")
    assert {e.properties["list"] for e in res} == {"OFAC SDN", "ONU", "UE"}
    day = datetime.now(UTC).date().isoformat()
    assert any("UE" in m and "no se pudo actualizar" in m and day in m for m in res.warnings)


async def test_lista_apagada_se_trata_como_ausente_y_el_paquete_apagado_corta(
    tmp_path: Path,
) -> None:
    await load(tmp_path)
    async with AsyncSession(get_engine()) as db:
        await db.execute(
            update(Dataset).where(Dataset.id == "sanctions.un_sc").values(enabled=False)
        )
        await db.commit()
    out = (await run(PERSON, "rastro.Person", "Ana Perez Garcia")).out
    assert {e.properties["list"] for e in out} == {"OFAC SDN", "UE"}
    async with AsyncSession(get_engine()) as db:
        await db.execute(update(Dataset).where(Dataset.id.in_(IDS)).values(enabled=False))
        await db.commit()
    with pytest.raises(DatasetAccessError):
        await run(PERSON, "rastro.Person", "Ana Perez Garcia")


async def test_datos_viejos_avisan_con_su_fecha(tmp_path: Path) -> None:
    await load(tmp_path)
    old = datetime.now(UTC) - timedelta(days=9)
    async with AsyncSession(get_engine()) as db:
        await db.execute(
            update(Dataset)
            .where(Dataset.id == "sanctions.eu_fsf")
            .values(generation_at=old, last_success_at=old)
        )
        await db.commit()
    res = await run(PERSON, "rastro.Person", "Ana Perez Garcia")
    assert "UE" in {e.properties["list"] for e in res}
    assert any("UE" in m and "desactualizada" in m and old.date().isoformat() in m
               for m in res.warnings)  # fmt: skip
