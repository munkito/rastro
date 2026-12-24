"""F12: un presupuesto de memoria común a `/state` y exportar, dentro de los 512 MiB de la API."""

import asyncio

import pytest

from rastro_api.core import membudget
from rastro_api.core.graph.read import STATE_MAX_BYTES
from rastro_api.core.imports import export as export_mod
from rastro_api.core.imports import export_run
from rastro_api.core.membudget import API_LIMIT, MemoryBudget
from rastro_api.core.slots import UserSlots
from tests.conftest import Client
from tests.graph_api_helpers import add, new_graph, op, post_ok


def test_las_partes_suman_menos_que_la_api() -> None:
    parts = membudget.BASELINE + membudget.POOL_BYTES + membudget.UPLOAD_AND_PREVIEW
    assert parts <= API_LIMIT
    # el peor caso de cada trabajo cabe solo en el fondo común, y `/state` cabe con una exportación
    assert STATE_MAX_BYTES <= membudget.POOL_BYTES
    assert STATE_MAX_BYTES + export_run.export_weight(False) <= membudget.POOL_BYTES
    assert export_run.export_weight(True) <= membudget.POOL_BYTES


def test_reservar_y_liberar() -> None:
    b = MemoryBudget(100)
    assert b.try_reserve(60) and not b.try_reserve(41) and b.try_reserve(40)
    b.release(60)
    assert b.try_reserve(60)
    b.release(10_000)
    assert b.used == 0 and not b.try_reserve(-1)


async def test_reserve_espera_a_que_se_libere() -> None:
    b = MemoryBudget(10)
    assert b.try_reserve(10)
    assert not await b.reserve(5, 0.1)
    asyncio.get_running_loop().call_later(0.1, b.release, 10)
    assert await b.reserve(5, 1.0)


async def test_exportar_sin_memoria_da_429_y_no_deja_reservas(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, gid = await new_graph(admin)
    await post_ok(admin, gid, 0, add("a.com"))
    full = MemoryBudget(1)
    monkeypatch.setattr(export_run, "POOL", full)
    r = await admin.get(f"/api/graphs/{gid}/export", params={"format": "core.csv"})
    assert r.status_code == 429 and r.json()["detail"] == "export_busy"
    assert full.used == 0


async def test_exportar_libera_la_reserva(admin: Client, monkeypatch: pytest.MonkeyPatch) -> None:
    _, gid = await new_graph(admin)
    await post_ok(admin, gid, 0, add("a.com"))
    pool = MemoryBudget(membudget.POOL_BYTES)
    monkeypatch.setattr(export_run, "POOL", pool)
    monkeypatch.setattr(export_run, "_SLOTS", UserSlots(2, 1))
    r = await admin.get(f"/api/graphs/{gid}/export", params={"format": "core.csv"})
    assert r.status_code == 200 and pool.used == 0


async def test_state_sin_memoria_da_429(admin: Client, monkeypatch: pytest.MonkeyPatch) -> None:
    from rastro_api.routers import graph_ops

    _, gid = await new_graph(admin)
    full = MemoryBudget(1)
    monkeypatch.setattr(graph_ops, "POOL", full)
    monkeypatch.setattr(graph_ops, "STATE_WAIT", 0.0)
    r = await admin.get(f"/api/graphs/{gid}/state")
    assert r.status_code == 429 and r.json()["detail"] == "state_busy"
    assert graph_ops.STATE_SLOTS.in_use == 0 and full.used == 0


async def test_state_libera_la_reserva(admin: Client, monkeypatch: pytest.MonkeyPatch) -> None:
    from rastro_api.routers import graph_ops

    _, gid = await new_graph(admin)
    pool = MemoryBudget(membudget.POOL_BYTES)
    monkeypatch.setattr(graph_ops, "POOL", pool)
    assert (await admin.get(f"/api/graphs/{gid}/state")).status_code == 200
    assert pool.used == 0


async def test_el_tope_cuenta_el_json_escapado_y_no_el_texto(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F5: una nota de caracteres de control pesa 6 bytes por carácter en el JSON (`\\u0001`)."""
    from sqlalchemy.ext.asyncio import AsyncSession

    from rastro_api.db.base import get_engine

    _, gid = await new_graph(admin)
    res = await post_ok(admin, gid, 0, add("a.com"))
    ent = next(f["id"] for f in res["results"][0]["effects"] if f["kind"] == "id_map")
    await post_ok(admin, gid, 1, op("update_entity", {"id": ent, "set": {"note": "\x01" * 2000}}))
    async with AsyncSession(get_engine()) as db:
        import uuid

        est = await export_mod.estimate_state_bytes(db, uuid.UUID(gid))
    real = len((await admin.get(f"/api/graphs/{gid}/state")).content)
    assert real > est + 8000  # la estimación se queda corta por el escapado
    cap = est + 4000
    monkeypatch.setattr(export_mod, "EXPORT_MAX_STATE_BYTES", cap)
    r = await admin.get(f"/api/graphs/{gid}/export", params={"format": "core.csv"})
    assert r.status_code == 413 and r.json()["detail"] == "export_too_large"
