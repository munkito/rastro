"""`create_run` con `origin` (F5 · E3, F5-PLAN §2.4): la ejecución de transform guarda de qué
machine, paso o trigger viene y lo audita."""

import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.transforms.runs import RunOrigin, create_run
from rastro_api.db.base import get_engine
from rastro_api.db.machine_models import MachineRun
from rastro_api.db.models import Case, Graph, User
from rastro_api.db.transform_models import TransformRun
from rastro_api.main import app
from rastro_api.routers.common import master_key
from tests.conftest import AuditReader, Client
from tests.graph_api_helpers import add, new_graph, post_ok
from tests.transform_fixtures import demo_registry


async def _setup(admin: Client) -> tuple[str, list[str]]:
    _, gid = await new_graph(admin)
    res = await post_ok(admin, gid, 0, add("www.ejemplo.com", type_id="rastro.DNSName"))
    ids = [f["id"] for f in res["results"][0]["effects"] if f["kind"] == "id_map"]
    return gid, ids


async def _launch(
    tmp_path: Path, gid: str, ids: list[str], origin: RunOrigin | None, *, with_machine: bool
) -> uuid.UUID:
    reg = demo_registry(tmp_path)
    async with AsyncSession(get_engine(), expire_on_commit=False) as db:
        graph = await db.get(Graph, uuid.UUID(gid))
        assert graph is not None
        case = await db.get(Case, graph.case_id)
        user = await db.scalar(select(User).where(User.username == "root"))
        assert case is not None and user is not None
        if with_machine:
            assert origin is not None and origin.machine_run_id is not None
            db.add(
                MachineRun(
                    id=origin.machine_run_id,
                    graph_id=graph.id,
                    case_id=case.id,
                    machine_ref="core.x",
                    definition={},
                    definition_sha256="0" * 64,
                    origin="manual",
                    status="running",
                    deadline_at=datetime.now(UTC) + timedelta(hours=1),
                    created_by=user.id,
                )
            )
            await db.flush()
        run, _ = await create_run(
            db,
            app.state.redis,
            registry=reg,
            master=master_key(),
            user=user,
            graph=graph,
            case=case,
            transform_id="demo.x.dns_to_ip",
            entity_ids=ids,
            limit=12,
            settings={},
            disclaimer_accepted=False,
            origin=origin,
        )
        await db.commit()
        return run.id


async def _row(run_id: uuid.UUID) -> object:
    async with AsyncSession(get_engine()) as db:
        row = await db.get(TransformRun, run_id)
        assert row is not None
        return (row.machine_run_id, row.machine_step, row.trigger_depth, row.trigger_ref)


async def test_without_origin_the_columns_keep_their_defaults(
    admin: Client, tmp_path: Path, audit_log: AuditReader
) -> None:
    gid, ids = await _setup(admin)
    run_id = await _launch(tmp_path, gid, ids, None, with_machine=False)
    assert await _row(run_id) == (None, None, 0, None)
    [entry] = await audit_log(action="transform.run")
    assert "machine_run_id" not in entry["details"]
    assert "trigger_ref" not in entry["details"]


async def test_machine_origin_is_stored_and_audited(
    admin: Client, tmp_path: Path, audit_log: AuditReader
) -> None:
    gid, ids = await _setup(admin)
    mid = uuid.uuid4()
    origin = RunOrigin(machine_run_id=mid, machine_step=3)
    run_id = await _launch(tmp_path, gid, ids, origin, with_machine=True)
    assert await _row(run_id) == (mid, 3, 0, None)
    [entry] = await audit_log(action="transform.run")
    assert entry["details"]["machine_run_id"] == str(mid)
    assert entry["details"]["machine_step"] == 3


async def test_trigger_origin_is_stored_and_audited(
    admin: Client, tmp_path: Path, audit_log: AuditReader
) -> None:
    gid, ids = await _setup(admin)
    origin = RunOrigin(trigger_depth=2, trigger_ref="core.hash_analysis")
    run_id = await _launch(tmp_path, gid, ids, origin, with_machine=False)
    assert await _row(run_id) == (None, None, 2, "core.hash_analysis")
    [entry] = await audit_log(action="transform.run")
    assert entry["details"]["trigger_ref"] == "core.hash_analysis"
    assert entry["details"]["trigger_depth"] == 2
