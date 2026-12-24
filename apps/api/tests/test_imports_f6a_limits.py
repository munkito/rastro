"""F6 (F7, F16, F17, F18): ningún usuario acapara las vistas previas, la memoria de las subidas
ni el disco de las importaciones pendientes; un parseo sigue ocupando su hueco hasta que su
proceso hijo está muerto de verdad."""

import asyncio
import threading
from pathlib import Path
from typing import Any, ClassVar

import pytest

from rastro_api.core.formats.registry import load_format_registry
from rastro_api.core.imports import jobs, limits
from rastro_api.core.imports.parse_run import ParseTimeout
from rastro_api.main import app
from rastro_api.settings import get_settings
from rastro_sdk.formats import ImporterSpec
from rastro_worker import imports as wi
from tests.conftest import Client
from tests.graph_api_helpers import new_graph
from tests.import_child_fixtures import write_format_package
from tests.test_imports_api import CSV, upload


@pytest.fixture(autouse=True)
def _fresh_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(limits, "gate", limits.Gate())
    monkeypatch.setattr(jobs.limits, "gate", limits.gate)


def _slow_spec(release: threading.Event) -> ImporterSpec:
    def slow(_src: Any) -> Any:
        release.wait(10)
        raise RuntimeError("fin")

    return ImporterSpec(
        id="x.slow",
        display_name="x",
        extensions=(".slow",),
        needs_mapping=True,
        parse=lambda s: None,  # type: ignore[arg-type,return-value]
        preview_func=slow,
    )


async def test_f6sec_f7_un_usuario_no_se_queda_con_los_dos_huecos(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    release = threading.Event()
    spec = _slow_spec(release)
    monkeypatch.setattr(jobs, "PREVIEW_TIMEOUT", 0.1)
    monkeypatch.setattr(jobs, "_PREVIEW_SLOTS", asyncio.Semaphore(2))
    with pytest.raises(jobs.ImportRejected) as first:
        await jobs.preview(spec, b"x", "a.slow", {}, "u1")
    assert first.value.code == "preview_timeout"  # su hilo sigue vivo
    with pytest.raises(jobs.ImportRejected) as again:
        await jobs.preview(spec, b"x", "a.slow", {}, "u1")
    assert again.value.status == 429 and again.value.code == "import_busy"
    # el otro hueco sigue libre para los demás
    with pytest.raises(jobs.ImportRejected) as other:
        await jobs.preview(spec, b"x", "a.slow", {}, "u2")
    assert other.value.code == "preview_timeout"
    release.set()
    await asyncio.sleep(0.3)
    assert not limits.gate.previews  # los hilos acabaron: nadie debe nada


def test_f6sec_f16_presupuesto_de_bytes_y_tope_por_usuario() -> None:
    g = limits.Gate()
    g.start_upload("u1", 60, 100)
    with pytest.raises(limits.ImportRejected) as over:
        g.start_upload("u2", 60, 100)
    assert over.value.status == 429 and over.value.code == "import_busy"
    g.start_upload("u1", 10, 100)
    with pytest.raises(limits.ImportRejected):  # tercera subida del mismo usuario
        g.start_upload("u1", 1, 100)
    g.end_upload("u1", 60)
    g.start_upload("u2", 60, 100)  # al liberar, vuelve a caber
    assert g.bytes == 70


async def test_f6sec_f16_subida_http_rechazada_sin_leer_el_cuerpo(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, gid = await new_graph(admin)
    monkeypatch.setattr(limits, "MAX_UPLOADS_PER_USER", 0)
    r = await upload(admin, gid, CSV.encode("latin-1"), "datos.csv")
    assert r.status_code == 429 and r.json()["detail"] == "import_busy"
    assert not limits.gate.bytes


async def test_f6sec_f16_el_presupuesto_se_libera_tras_la_subida(admin: Client) -> None:
    _, gid = await new_graph(admin)
    r = await upload(admin, gid, CSV.encode("latin-1"), "datos.csv")
    assert r.status_code == 201
    assert limits.gate.bytes == 0 and not limits.gate.uploads


async def test_f6sec_f17_tope_de_pendientes_por_usuario(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(limits, "MAX_PENDING_PER_USER", 1)
    _, g1 = await new_graph(admin)
    _, g2 = await new_graph(admin)
    first = await upload(admin, g1, CSV.encode("latin-1"), "datos.csv")
    assert first.status_code == 201
    second = await upload(admin, g2, CSV.encode("latin-1"), "datos.csv")
    assert second.status_code == 429 and second.json()["detail"] == "import_busy"
    iid = first.json()["import"]["id"]
    assert (await admin.post(f"/api/imports/{iid}/cancel")).status_code == 202
    third = await upload(admin, g2, CSV.encode("latin-1"), "datos.csv")
    assert third.status_code == 201  # al cancelar, vuelve a haber sitio


# --- F18: el hueco del worker no se libera con el análisis todavía vivo ------------------------
# Desde F8-07 el análisis es un proceso hijo que se mata al vencer el plazo (antes, un hilo que
# seguía vivo): el hueco se suelta cuando el hijo está muerto, no cuando `run_import` sale.


class _Job:
    id = "00000000-0000-0000-0000-0000000000f1"
    format_id = "ftest.hostil"
    filename = "a.hostil"
    mapping = None
    options: ClassVar[dict[str, Any]] = {}
    data = b"hang"


async def test_f6sec_f18_el_hueco_se_libera_cuando_el_hijo_muere(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    redis = app.state.redis
    formats = load_format_registry(write_format_package(tmp_path / "plugins"))
    monkeypatch.setattr(get_settings(), "import_parse_seconds", 3)
    key = _Job.id
    assert await wi._slot(redis, key)
    ctx = {"formats": formats, "redis": redis}
    work = asyncio.ensure_future(wi._parse(ctx, _Job()))  # type: ignore[arg-type]
    await asyncio.sleep(1)
    await wi._release_slot(redis, key)  # lo que hace `run_import` si sale antes
    assert await redis.zscore(wi.SLOT_KEY, key) is not None  # el hijo sigue: el hueco, también
    assert key in wi._LIVE_PARSES
    with pytest.raises(ParseTimeout):
        await work
    await asyncio.sleep(0.3)
    assert await redis.zscore(wi.SLOT_KEY, key) is None and key not in wi._LIVE_PARSES


async def test_f6sec_f18_con_hilos_vivos_no_se_arranca_otro(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    loop = asyncio.get_running_loop()
    live = {f"{i}": loop.create_future() for i in range(wi.MAX_PARALLEL)}
    monkeypatch.setattr(wi, "_LIVE_PARSES", live)
    assert not await wi._can_start(app.state.redis, "00000000-0000-0000-0000-0000000000f2")
    live.clear()
    assert await wi._can_start(app.state.redis, "00000000-0000-0000-0000-0000000000f2")
    await app.state.redis.zrem(wi.SLOT_KEY, "00000000-0000-0000-0000-0000000000f2")
