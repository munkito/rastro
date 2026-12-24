"""Un caso purgado (F8-03) es de solo lectura: operaciones del grafo, transforms, machines,
importaciones y propuestas del agente dan 409 `case_purged`. Leer sigue funcionando."""

import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.graph.ops import CasePurged, OpIn, submit_ops
from rastro_api.core.transforms.registry import TransformRegistry
from rastro_api.db.base import get_engine
from rastro_api.main import app
from tests.agent_request_support import graph_with as agent_graph
from tests.agent_request_support import new_token, propose_error
from tests.conftest import Client
from tests.graph_api_helpers import add, post, state
from tests.machine_run_fixtures import ONE_RUN, case_of, create_machine, graph_dns, launch
from tests.retention_support import mark_purged
from tests.test_imports_api import upload
from tests.test_transforms_runs_api import start

pytest_plugins = ["tests.machine_run_fixtures"]


def _purged(r: object) -> None:
    status, body = getattr(r, "status_code"), getattr(r, "json")()  # noqa: B009
    assert (status, body["detail"]) == (409, "case_purged"), body


async def test_graph_ops_are_rejected_but_reads_work(admin: Client) -> None:
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    await mark_purged(await case_of(gid))
    _purged(await post(admin, gid, 1, add("otro.com")))
    assert len((await state(admin, gid))["entities"]) == 1


async def test_submit_ops_refuses_a_purged_case(admin: Client) -> None:
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    await mark_purged(await case_of(gid))
    async with AsyncSession(get_engine()) as db:
        with pytest.raises(CasePurged):
            ops = [OpIn(uuid.uuid4(), "add_entities", add("x.com")["payload"])]
            await submit_ops(db, uuid.UUID(gid), 1, ops, catalog=app.state.catalog, author="admin")
        await db.rollback()


async def test_transform_and_machine_runs_are_rejected(
    admin: Client, reg: TransformRegistry
) -> None:
    ref = await create_machine(admin, ONE_RUN)
    gid, ids = await graph_dns(admin, "www.ejemplo.com")
    await mark_purged(await case_of(gid))
    _purged(await start(admin, gid, "demo.x.dns_to_ip", ids))
    _purged(await launch(admin, gid, ref, ids))


async def test_imports_are_rejected(admin: Client) -> None:
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    await mark_purged(await case_of(gid))
    _purged(await upload(admin, gid, b"dominio\nejemplo.com\n", "datos.csv"))


async def test_agent_requests_are_rejected(admin: Client, reg: TransformRegistry) -> None:
    raw = await new_token()
    case_id, gid, ids = await agent_graph(admin, "rastro.DNSName", "www.ejemplo.com")
    await mark_purged(case_id)
    assert await propose_error(raw, gid, "demo.x.dns_to_ip", ids) == "case_purged"
