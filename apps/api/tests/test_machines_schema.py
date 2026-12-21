"""Migración 0012 (F5 · E3): tablas de machines y restricciones que no dependen del código."""

import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.db.base import get_engine
from rastro_api.db.machine_models import MachineRun
from rastro_api.db.models import Graph, User
from rastro_api.db.transform_models import TransformRun
from tests.graph_api_helpers import new_graph

F5_TABLES = {
    "machines",
    "machine_runs",
    "machine_run_steps",
    "machine_run_entities",
    "graph_triggers",
    "machine_schedules",
    "machine_settings",
    "notifications",
    "notification_webhooks",
}


async def test_all_f5_tables_and_transform_run_columns_exist(started_app: None) -> None:
    async with get_engine().connect() as conn:
        tables = set(
            (
                await conn.execute(
                    text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
                )
            ).scalars()
        )
        cols = set(
            (
                await conn.execute(
                    text(
                        "SELECT column_name FROM information_schema.columns"
                        " WHERE table_name = 'transform_runs'"
                    )
                )
            ).scalars()
        )
    assert tables >= F5_TABLES
    assert {"machine_run_id", "machine_step", "trigger_depth", "trigger_ref"} <= cols


async def test_machine_settings_has_its_single_default_row(started_app: None) -> None:
    async with get_engine().connect() as conn:
        rows = (await conn.execute(text("SELECT * FROM machine_settings"))).mappings().all()
    assert len(rows) == 1
    assert rows[0]["id"] == 1 and rows[0]["triggers_enabled"] and rows[0]["schedules_enabled"]
    async with get_engine().connect() as conn:
        with pytest.raises(IntegrityError):
            await conn.execute(text("INSERT INTO machine_settings (id) VALUES (2)"))


async def _run(db: AsyncSession, graph: Graph, user: User, status: str) -> MachineRun:
    run = MachineRun(
        graph_id=graph.id,
        case_id=graph.case_id,
        machine_ref="core.x",
        definition={},
        definition_sha256="0" * 64,
        origin="manual",
        status=status,
        deadline_at=datetime.now(UTC) + timedelta(hours=24),
        created_by=user.id,
    )
    db.add(run)
    await db.flush()
    return run


async def test_one_active_run_per_graph_and_user(admin: httpx.AsyncClient) -> None:
    _, gid = await new_graph(admin)
    async with AsyncSession(get_engine(), expire_on_commit=False) as db:
        graph = await db.get(Graph, uuid.UUID(gid))
        user = await db.scalar(select(User).where(User.username == "root"))
        assert graph is not None and user is not None
        await _run(db, graph, user, "done")
        await _run(db, graph, user, "cancelled")
        await _run(db, graph, user, "paused")  # la única activa
        await db.commit()
        with pytest.raises(IntegrityError):
            await _run(db, graph, user, "waiting_user")
        await db.rollback()
        graph = await db.get(Graph, uuid.UUID(gid))
        user = await db.scalar(select(User).where(User.username == "root"))
        assert graph is not None and user is not None
        with pytest.raises(IntegrityError):
            await _run(db, graph, user, "bogus")  # estado fuera de la lista


async def test_transform_run_origin_defaults_and_set_null(admin: httpx.AsyncClient) -> None:
    _, gid = await new_graph(admin)
    async with AsyncSession(get_engine(), expire_on_commit=False) as db:
        graph = await db.get(Graph, uuid.UUID(gid))
        user = await db.scalar(select(User).where(User.username == "root"))
        assert graph is not None and user is not None
        mrun = await _run(db, graph, user, "running")
        trun = TransformRun(
            graph_id=graph.id,
            case_id=graph.case_id,
            transform_id="core.dns.domain_to_ipv4",
            transform_version="1",
            settings={},
            limit=12,
            created_by=user.id,
            machine_run_id=mrun.id,
            machine_step=1,
        )
        db.add(trun)
        await db.commit()
        await db.refresh(trun)
        assert trun.trigger_depth == 0 and trun.trigger_ref is None
        await db.delete(mrun)
        await db.commit()
        await db.refresh(trun)
        assert trun.machine_run_id is None  # borrar la ejecución no borra sus hijas


async def test_machine_yaml_over_64_kib_is_rejected_by_the_db(admin: httpx.AsyncClient) -> None:
    async with AsyncSession(get_engine(), expire_on_commit=False) as db:
        user = await db.scalar(select(User).where(User.username == "root"))
        assert user is not None
        stmt = text(
            "INSERT INTO machines (id, name, yaml, definition, created_by)"
            " VALUES (:id, 'x', :yaml, '{}'::jsonb, :u)"
        )
        with pytest.raises(IntegrityError):
            await db.execute(stmt, {"id": uuid.uuid4(), "yaml": "é" * 40000, "u": user.id})
