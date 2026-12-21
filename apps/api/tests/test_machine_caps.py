"""Topes de una ejecución de machine (F5-13): `max_entities` tras aplicar el paso entero,
`max_jobs` antes de lanzarlo y `waiting_capacity` cuando la cola del usuario está llena."""

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.machines import caps
from rastro_api.core.transforms.registry import TransformRegistry
from rastro_api.db.base import get_engine
from rastro_api.db.notification_models import Notification
from tests.conftest import AuditReader, Client
from tests.graph_api_helpers import state
from tests.machine_run_fixtures import (
    create_machine,
    drain,
    get_run,
    graph_dns,
    launch,
    launched,
    tick,
    wctx,
)
from tests.test_machine_steps import by_value, machine

pytest_plugins = ["tests.machine_run_fixtures"]


async def test_max_entities_falla_tras_aplicar_el_paso(
    admin: Client, reg: TransformRegistry, audit_log: AuditReader
) -> None:
    ctx = wctx(reg)
    yaml = machine(
        "run: demo.x.dns_to_ip\n    settings: {n: 3}", "bookmark: red", extra="max_entities: 2\n"
    )
    gid, run = await launched(admin, yaml)
    await drain(ctx)
    got = await get_run(admin, run["id"])
    assert got["status"] == "error" and got["error"]["code"] == "max_entities"
    assert len(by_value(await state(admin, gid), "rastro.IPv4Address")) == 3  # el paso entero
    [entry] = await audit_log(action="machine.failed")
    assert entry["actor_kind"] == "machine" and entry["details"]["code"] == "max_entities"
    async with AsyncSession(get_engine()) as db:
        kinds = (await db.scalars(select(Notification.kind))).all()
    assert list(kinds) == ["machine_failed"]


async def test_max_jobs(
    admin: Client, reg: TransformRegistry, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(caps, "MAX_JOBS", 1)
    ctx = wctx(reg)
    _, run = await launched(admin, machine("run: demo.x.dns_to_ip"), "a.com", "b.com")
    await drain(ctx)
    got = await get_run(admin, run["id"])
    assert got["status"] == "error" and got["error"]["code"] == "max_jobs" and got["jobs"] == 0


async def test_sin_sitio_espera_y_luego_avanza(
    admin: Client, reg: TransformRegistry, monkeypatch: pytest.MonkeyPatch
) -> None:

    monkeypatch.setattr(caps, "MAX_PENDING_JOBS_PER_USER", 2)
    ctx = wctx(reg)
    gid, ids = await graph_dns(admin, "a.com", "b.com", "c.com")
    plain = await admin.post(
        f"/api/graphs/{gid}/runs", json={"transform_id": "demo.x.dns_to_ip", "entity_ids": ids[:2]}
    )
    assert plain.status_code == 202, plain.text
    ref = await create_machine(admin, machine("run: demo.x.dns_to_ip"))
    run = (await launch(admin, gid, ref, ids[2:])).json()
    await drain(ctx, only="advance_machine")
    got = await get_run(admin, run["id"])
    assert got["status"] == "waiting_capacity" and got["steps"] == [] and got["jobs"] == 0
    await drain(ctx, only="run_transform")  # se vacía la cola del usuario
    assert await tick(ctx) == 1
    await drain(ctx)
    got = await get_run(admin, run["id"])
    assert got["status"] == "done" and got["jobs"] == 1
