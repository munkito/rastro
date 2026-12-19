"""Exportar síncrono: un solo hueco para todos, que no se libera hasta que acaba el hilo (F-3)."""

import asyncio
import threading
from typing import Any

import pytest

from rastro_api.core.imports import export as export_mod
from rastro_api.core.imports import export_run
from rastro_sdk.formats import ExporterSpec
from tests.conftest import Client
from tests.graph_api_helpers import add, new_graph, post_ok


def _spec(write: Any) -> ExporterSpec:
    return ExporterSpec(
        id="x.slow", display_name="x", extension=".x", media_type="text/plain", write=write
    )


async def _run(spec: ExporterSpec) -> bytes:
    async def gather() -> Any:
        return object()

    _eg, body = await export_run.run_export(gather, spec)
    return body


async def test_el_hueco_no_se_libera_hasta_que_acaba_el_hilo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    release, started = threading.Event(), threading.Event()

    def slow(_eg: Any) -> bytes:
        started.set()
        release.wait(10)
        return b"ok"

    monkeypatch.setattr(export_run, "EXPORT_TIMEOUT", 0.2)
    monkeypatch.setattr(export_run, "_SLOTS", asyncio.Semaphore(1))
    with pytest.raises(export_run.ExportRejected) as first:
        await _run(_spec(slow))
    assert first.value.code == "export_timeout" and started.is_set()
    # el hilo sigue escribiendo: ninguna otra exportación (con o sin evidencias) entra
    with pytest.raises(export_run.ExportRejected) as second:
        await _run(_spec(lambda _eg: b"x"))
    assert second.value.status == 429 and second.value.code == "export_busy"
    release.set()
    await asyncio.sleep(0.3)
    assert await _run(_spec(lambda _eg: b"x")) == b"x"


async def test_el_hueco_se_libera_si_falla_la_reunion_de_datos(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(export_run, "_SLOTS", asyncio.Semaphore(1))

    async def boom() -> Any:
        raise RuntimeError("bd")

    with pytest.raises(RuntimeError):
        await export_run.run_export(boom, _spec(lambda _eg: b"x"))
    assert await _run(_spec(lambda _eg: b"x")) == b"x"


async def test_la_api_contesta_429_con_el_hueco_ocupado(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, gid = await new_graph(admin)
    sem = asyncio.Semaphore(1)
    await sem.acquire()
    monkeypatch.setattr(export_run, "_SLOTS", sem)
    r = await admin.get(f"/api/graphs/{gid}/export", params={"format": "core.csv"})
    assert r.status_code == 429 and r.json()["detail"] == "export_busy"


async def test_un_usuario_no_puede_exportar_sin_freno(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    from rastro_api.core.auth import ratelimit

    monkeypatch.setattr(ratelimit, "EXPORT_MAX_PER_WINDOW", 2)
    _, gid = await new_graph(admin)
    codes = [
        (await admin.get(f"/api/graphs/{gid}/export", params={"format": "core.csv"})).status_code
        for _ in range(3)
    ]
    assert codes == [200, 200, 429]


async def test_el_tamano_se_estima_antes_de_leer_el_estado(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, gid = await new_graph(admin)
    await post_ok(admin, gid, 0, add("a.com"))
    monkeypatch.setattr(export_mod, "EXPORT_MAX_STATE_BYTES", 100)

    async def never(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("no debía traer el estado")

    monkeypatch.setattr(export_mod, "state_json", never)
    r = await admin.get(f"/api/graphs/{gid}/export", params={"format": "core.csv"})
    assert r.status_code == 413 and r.json()["detail"] == "export_too_large"
