"""Purga por retención, hallazgos del escaneo de F8 (F16, F23): errores de jobs de transform y
grafos creados mientras se purga."""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.cases import purge
from rastro_api.db.base import get_engine
from rastro_api.db.graph_models import Entity
from rastro_api.db.models import Case, Graph
from rastro_api.db.transform_models import TransformJob, TransformRun
from rastro_api.main import app
from rastro_worker import retention_tick
from tests.conftest import MakeClient
from tests.retention_support import (
    TODAY,
    days,
    make_case,
    mark_purged,
    populate,
    set_retention,
    user_id,
)

PHONE = "+34 61 234 5"


def _ctx() -> dict[str, Any]:
    return {"catalog": app.state.catalog}


async def test_purge_clears_personal_values_in_job_errors(make_user: MakeClient) -> None:
    ana = await make_user("ana")
    case_id, gid = await make_case(ana, "errores")
    ids = await populate(ana, gid)
    uid = await user_id(ana)
    async with AsyncSession(get_engine()) as db:
        run = TransformRun(
            graph_id=uuid.UUID(gid), case_id=uuid.UUID(case_id), transform_id="core.phone.parse",
            transform_version="1", settings={}, limit=10, created_by=uuid.UUID(uid),
        )  # fmt: skip
        db.add(run)
        await db.flush()
        run_id = run.id
        for err in (f"SourceError: '{PHONE}' no es un teléfono posible", None):
            db.add(
                TransformJob(
                    run_id=run.id, input_entity_id=uuid.UUID(ids["person"]), status="error",
                    error=err, error_code="x",
                )
            )  # fmt: skip
        await db.commit()
    await set_retention(case_id, TODAY - days(7))

    assert (await retention_tick.run(_ctx(), today=TODAY))["purged"] == 1

    async with AsyncSession(get_engine()) as db:
        rows = (await db.scalars(select(TransformJob).where(TransformJob.run_id == run_id))).all()
    assert len(rows) == 2
    assert all(PHONE not in (j.error or "") for j in rows)
    assert sorted(j.error is None for j in rows) == [False, True]  # lo que no había, sigue sin
    assert all(j.error_code == "x" for j in rows)


async def test_graph_created_while_purge_waits_is_purged_too(
    make_user: MakeClient, monkeypatch: Any
) -> None:
    ana = await make_user("ana")
    case_id, gid = await make_case(ana, "carrera")
    await populate(ana, gid)
    await set_retention(case_id, TODAY - days(7))
    late = uuid.uuid4()
    real = purge._graph_ids

    async def racy(db: AsyncSession, cid: uuid.UUID) -> list[uuid.UUID]:
        out = await real(db, cid)
        if not getattr(racy, "done", False):
            racy.done = True  # type: ignore[attr-defined]
            # otra sesión crea el grafo y le escribe antes de que la purga tenga el bloqueo del caso
            async with AsyncSession(get_engine()) as other:
                other.add(Graph(id=late, case_id=uuid.UUID(case_id), name="tardío"))
                await other.flush()
                other.add(
                    Entity(
                        id=uuid.uuid4(), graph_id=late, type_id="rastro.Person", value="Zoe Tarde",
                        value_norm="zoe tarde", properties={}, display_overrides={}, weight=0,
                        note="", overlays=[], pinned=False, x=0.0, y=0.0, created_by="ana",
                        created_at=datetime.now(UTC), updated_at=datetime.now(UTC), provenance=[],
                    )
                )  # fmt: skip
                await other.commit()
        return out

    monkeypatch.setattr(purge, "_graph_ids", racy)
    assert (await retention_tick.run(_ctx(), today=TODAY))["purged"] == 1

    async with AsyncSession(get_engine()) as db:
        left = (await db.scalars(select(Entity.value).where(Entity.graph_id == late))).all()
        case = await db.get(Case, uuid.UUID(case_id))
    assert left == []
    assert case is not None and case.purged_at is not None


async def test_purged_case_refuses_new_graphs(make_user: MakeClient) -> None:
    ana = await make_user("ana")
    case_id, _ = await make_case(ana, "purgado")
    await mark_purged(case_id)
    r = await ana.post(f"/api/cases/{case_id}/graphs", json={"name": "otro"})
    assert (r.status_code, r.json()["detail"]) == (409, "case_purged")


async def test_purge_clears_run_settings(make_user: MakeClient) -> None:
    """Los ajustes de una ejecución (`transform_runs.settings`) pueden llevar texto del analista
    (una consulta, un nombre): la purga los vacía (pasada dirigida de F8)."""
    ana = await make_user("ana")
    case_id, gid = await make_case(ana, "ajustes")
    await populate(ana, gid)
    uid = await user_id(ana)
    async with AsyncSession(get_engine()) as db:
        run = TransformRun(
            graph_id=uuid.UUID(gid), case_id=uuid.UUID(case_id), transform_id="core.search.q",
            transform_version="1", settings={"query": PHONE}, limit=10, created_by=uuid.UUID(uid),
        )  # fmt: skip
        db.add(run)
        await db.flush()
        run_id = run.id
        await db.commit()
    await set_retention(case_id, TODAY - days(7))

    assert (await retention_tick.run(_ctx(), today=TODAY))["purged"] == 1

    async with AsyncSession(get_engine()) as db:
        got = await db.get(TransformRun, run_id)
    assert got is not None and got.settings == {}
