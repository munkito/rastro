"""F6 (auditoría): huecos acotados para exportar, /state e informes (F15, F35, F47)."""

import asyncio
import threading
from typing import Any

import pytest

from rastro_api.core.imports import export_run
from rastro_api.core.slots import UserSlots
from rastro_sdk.formats import ExporterSpec
from tests.conftest import Client, MakeClient
from tests.graph_api_helpers import new_graph
from tests.test_reports_api import body, graph_with


def test_f6sec_slots_tope_global_y_por_usuario() -> None:
    s = UserSlots(2, 1)
    assert s.try_acquire("a")
    assert not s.try_acquire("a")  # uno por usuario
    assert s.try_acquire("b")
    assert not s.try_acquire("c")  # dos en total
    s.release("a")
    assert s.try_acquire("c")
    assert s.in_use == 2


async def test_f6sec_slots_espera_acotada() -> None:
    s = UserSlots(1, 1)
    assert s.try_acquire("a")
    assert not await s.acquire("b", wait=0.1)
    asyncio.get_running_loop().call_later(0.05, s.release, "a")
    assert await s.acquire("b", wait=1.0)


def _spec(write: Any) -> ExporterSpec:
    return ExporterSpec(
        id="x.slow", display_name="x", extension=".x", media_type="text/plain", write=write
    )


async def test_f6sec_f47_un_usuario_no_acapara_los_huecos_de_exportar(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(export_run, "_SLOTS", UserSlots(2, 1))
    release, started = threading.Event(), threading.Event()

    def slow(_eg: Any) -> bytes:
        started.set()
        release.wait(10)
        return b"ok"

    async def gather() -> Any:
        return object()

    first = asyncio.create_task(export_run.run_export(gather, _spec(slow), "ana"))
    for _ in range(100):
        if started.is_set():
            break
        await asyncio.sleep(0.01)
    # ana ya tiene su hueco: el segundo es 429, pero queda uno libre para otro usuario
    with pytest.raises(export_run.ExportRejected) as e:
        await export_run.run_export(gather, _spec(lambda _eg: b"x"), "ana")
    assert e.value.code == "export_busy"
    _eg, out = await export_run.run_export(gather, _spec(lambda _eg: b"x"), "beto")
    assert out == b"x"
    release.set()
    await first


async def test_f6sec_f35_state_contesta_429_sin_hueco(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    from rastro_api.routers import graph_ops

    _, gid = await new_graph(admin)
    full = UserSlots(1, 1)
    assert full.try_acquire("otro")
    monkeypatch.setattr(graph_ops, "STATE_SLOTS", full)
    monkeypatch.setattr(graph_ops, "STATE_WAIT", 0.0)
    r = await admin.get(f"/api/graphs/{gid}/state")
    assert r.status_code == 429 and r.json()["detail"] == "state_busy"
    full.release("otro")
    assert (await admin.get(f"/api/graphs/{gid}/state")).status_code == 200
    assert full.in_use == 0  # el hueco se devuelve


async def test_f6sec_f15_informe_comprueba_el_rol_antes_de_leer_el_cuerpo(
    admin: Client, make_user: MakeClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from rastro_api.routers import reports

    called = False

    async def spy(*_a: Any, **_k: Any) -> bytes:
        nonlocal called
        called = True
        return b"{}"

    monkeypatch.setattr(reports, "read_capped", spy)
    cid, gid = await graph_with(admin, "a.com")
    vie = await make_user("vief6c", "viewer")
    users = {u["username"]: u["id"] for u in (await admin.get("/api/users")).json()}
    await admin.put(f"/api/cases/{cid}/members/{users['vief6c']}", json={"role": "viewer"})
    r = await vie.post(f"/api/graphs/{gid}/reports", json=body())
    assert r.status_code == 403
    assert called is False


async def test_f6sec_f15_informe_contesta_429_sin_hueco(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    from rastro_api.routers import reports

    _, gid = await graph_with(admin, "a.com")
    full = UserSlots(1, 1)
    assert full.try_acquire("otro")
    monkeypatch.setattr(reports, "REPORT_SLOTS", full)
    monkeypatch.setattr(reports, "REPORT_WAIT", 0.0)
    r = await admin.post(f"/api/graphs/{gid}/reports", json=body())
    assert r.status_code == 429 and r.json()["detail"] == "report_busy"
    full.release("otro")
    assert (await admin.post(f"/api/graphs/{gid}/reports", json=body())).status_code == 202
    assert full.in_use == 0
