"""Reparto justo entre usuarios (S5c): tope de ejecuciones activas por usuario, tope de
activaciones de triggers y barridos de programaciones y triggers acotados y repartidos."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.machines import caps
from rastro_api.core.transforms.registry import TransformRegistry
from rastro_api.db.base import get_engine
from rastro_api.db.machine_models import MachineSchedule
from rastro_api.main import app
from rastro_worker import schedule_tick, triggers_tick
from tests.conftest import Client, MakeClient
from tests.machine_run_fixtures import (
    create_machine,
    drain,
    graph_dns,
    launch,
    wctx,
)
from tests.schedule_fixtures import WATCH_MACHINE, Watch, schedule_body, watch
from tests.test_machine_steps import machine
from tests.trigger_fixtures import DNS, enable, treg, trigger_yaml

pytest_plugins = ["tests.machine_run_fixtures", "tests.trigger_fixtures"]
__all__ = ["treg", "watch"]


async def test_tope_de_ejecuciones_activas_por_usuario(
    admin: Client, reg: TransformRegistry, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(caps, "MAX_ACTIVE_RUNS_PER_USER", 1)
    ref = await create_machine(admin, machine("run: demo.x.dns_to_ip"))
    g1, ids1 = await graph_dns(admin, "a.com")
    g2, ids2 = await graph_dns(admin, "b.com")
    assert (await launch(admin, g1, ref, ids1)).status_code == 202
    r = await launch(admin, g2, ref, ids2)  # otro grafo: no es `machine_run_active`
    assert r.status_code == 429, r.text
    assert r.json()["detail"] == "machine_runs_limit" and r.json()["limit"] == 1
    await drain(wctx(reg))  # la primera termina y libera el hueco
    assert (await launch(admin, g2, ref, ids2)).status_code == 202


async def test_el_tope_de_ejecuciones_es_por_usuario(
    admin: Client, make_user: MakeClient, reg: TransformRegistry, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(caps, "MAX_ACTIVE_RUNS_PER_USER", 1)
    ana = await make_user("ana")
    ref = await create_machine(admin, machine("run: demo.x.dns_to_ip"))
    g1, ids1 = await graph_dns(admin, "a.com")
    g2, ids2 = await graph_dns(ana, "b.com")
    assert (await launch(admin, g1, ref, ids1)).status_code == 202
    assert (await launch(ana, g2, ref, ids2)).status_code == 202


async def test_tope_de_triggers_por_usuario_y_por_grafo(
    admin: Client, treg: TransformRegistry, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(caps, "MAX_TRIGGERS_PER_USER", 2)
    monkeypatch.setattr(caps, "MAX_TRIGGERS_PER_GRAPH", 1)
    g1, _ = await graph_dns(admin, "a.com")
    g2, _ = await graph_dns(admin, "b.com")
    m1 = await create_machine(admin, trigger_yaml("T1", DNS, "demo.t.dns_sub"))
    m2 = await create_machine(admin, trigger_yaml("T2", DNS, "demo.t.dns_sub"))
    assert (await enable(admin, g1, m1)).status_code == 200
    assert (await enable(admin, g1, m1)).status_code == 200  # ya activa: no suma
    r = await enable(admin, g1, m2)
    assert r.status_code == 429 and r.json()["detail"] == "trigger_limit"
    assert r.json()["scope"] == "graph"
    assert (await enable(admin, g2, m1)).status_code == 200
    monkeypatch.setattr(caps, "MAX_TRIGGERS_PER_GRAPH", 5)
    r = await enable(admin, g2, m2)  # tercera activación del usuario
    assert r.status_code == 429 and r.json()["scope"] == "user" and r.json()["limit"] == 2
    off = await admin.put(f"/api/graphs/{g1}/triggers/{m1}", json={"enabled": False})
    assert off.status_code == 200
    assert (await enable(admin, g2, m2)).status_code == 200  # desactivar libera el hueco


async def _due_schedule(
    client: Client, ref: str, label: str, at: datetime, retry: bool = False
) -> uuid.UUID:
    gid, ids = await graph_dns(client, f"{label}.ejemplo.com")
    r = await client.post(f"/api/graphs/{gid}/schedules", json=schedule_body(ref, ids))
    assert r.status_code == 201, r.text
    sid = uuid.UUID(r.json()["id"])
    async with AsyncSession(get_engine()) as db:
        await db.execute(
            update(MachineSchedule)
            .where(MachineSchedule.id == sid)
            .values(next_run_at=at, retry_until=at + timedelta(hours=1) if retry else None)
        )
        await db.commit()
    return sid


async def test_las_que_reintentan_no_dejan_sin_turno_a_los_demas(
    watch: Watch, admin: Client, make_user: MakeClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    ana, bob = await make_user("ana"), await make_user("bob")
    ref_a = await create_machine(ana, WATCH_MACHINE)
    ref_b = await create_machine(bob, WATCH_MACHINE)
    t0 = datetime.now(UTC) - timedelta(hours=5)
    retrying = await _due_schedule(ana, ref_a, "r1", t0, retry=True)  # la más antigua
    fresh1 = await _due_schedule(ana, ref_a, "a2", t0 + timedelta(minutes=1))
    fresh2 = await _due_schedule(ana, ref_a, "a3", t0 + timedelta(minutes=2))
    other = await _due_schedule(bob, ref_b, "b1", t0 + timedelta(minutes=3))
    monkeypatch.setattr(schedule_tick, "BATCH", 2)
    monkeypatch.setattr(schedule_tick, "PER_OWNER", 2)
    async with AsyncSession(get_engine()) as db:
        first = await schedule_tick.due_ids(db, datetime.now(UTC))
    # por turnos: la 1.ª nueva de cada dueño; la que reintenta va la última de su dueño
    assert first == [fresh1, other]
    assert retrying not in first and fresh2 not in first


async def test_un_dueño_no_llena_el_lote(
    watch: Watch, make_user: MakeClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    ana, bob = await make_user("ana"), await make_user("bob")
    ref_a = await create_machine(ana, WATCH_MACHINE)
    ref_b = await create_machine(bob, WATCH_MACHINE)
    t0 = datetime.now(UTC) - timedelta(hours=5)
    mine = [await _due_schedule(ana, ref_a, f"a{i}", t0 + timedelta(minutes=i)) for i in range(3)]
    other = await _due_schedule(bob, ref_b, "b1", t0 + timedelta(hours=1))
    monkeypatch.setattr(schedule_tick, "PER_OWNER", 1)
    async with AsyncSession(get_engine()) as db:
        got = await schedule_tick.due_ids(db, datetime.now(UTC))
    assert sorted(got) == sorted([mine[0], other])


async def test_barrido_de_triggers_acotado_con_cursor(
    admin: Client, treg: TransformRegistry, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx: dict[str, Any] = {**wctx(treg), "machines": None}
    gid, _ = await graph_dns(admin, "a.com")
    refs = [
        await create_machine(admin, trigger_yaml(f"T{i}", DNS, "demo.t.dns_sub")) for i in range(3)
    ]
    for ref in refs:
        assert (await enable(admin, gid, ref)).status_code == 200
    seen: list[str] = []

    async def fake_fire(db: Any, deps: Any, graph_id: uuid.UUID, ref: str) -> list[Any]:
        seen.append(ref)
        return []

    monkeypatch.setattr(triggers_tick, "fire", fake_fire)
    monkeypatch.setattr(triggers_tick, "SWEEP_BATCH", 2)
    await ctx["redis"].delete(triggers_tick.CURSOR_KEY)
    for _ in range(3):
        await triggers_tick.run(ctx)
    assert len(seen) == 5  # 2 + 1 (fin de la vuelta) + 2 (otra vuelta): nunca más de 2 por barrido
    assert set(seen[:3]) == set(refs)  # sin repetir hasta completar la vuelta


async def test_programacion_reintenta_con_el_tope_de_ejecuciones(
    watch: Watch, make_user: MakeClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(caps, "MAX_ACTIVE_RUNS_PER_USER", 1)
    ana = await make_user("ana")
    ref = await create_machine(ana, WATCH_MACHINE)
    g1, ids1 = await graph_dns(ana, "a.ejemplo.com")
    assert (await launch(ana, g1, ref, ids1)).status_code == 202  # ocupa el único hueco
    at = datetime.now(UTC) - timedelta(minutes=5)
    sid = await _due_schedule(ana, ref, "b", at)
    ctx = {**wctx(watch.reg), "machines": app.state.machines}
    await schedule_tick.run(ctx)
    async with AsyncSession(get_engine()) as db:
        sched = await db.get(MachineSchedule, sid)
    assert sched is not None and sched.enabled and sched.stopped_reason is None
    assert sched.retry_until is not None  # reintenta, no se detiene
