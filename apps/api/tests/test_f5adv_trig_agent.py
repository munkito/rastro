"""F10 (auditoría 22/12): lo que añade un agente por MCP (`author_kind = agent`) no dispara
triggers; lo mismo añadido por una persona sí (docs/api/F5.md, F7.md §5)."""

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.graph.ops import OpIn, submit_ops
from rastro_api.core.transforms.registry import TransformRegistry
from rastro_api.db.base import get_engine
from rastro_api.db.models import Graph
from rastro_api.db.transform_models import TransformJob, TransformRun
from rastro_api.main import app
from tests.conftest import Client
from tests.f5adv_trig_fixtures import add_dns, ctx_for
from tests.machine_run_fixtures import graph_dns, tick
from tests.trigger_fixtures import DNS, enabled_machine, trigger_yaml

pytest_plugins = ["tests.trigger_fixtures"]

TO_PHRASE = trigger_yaml("A a B", DNS, "demo.t.dns_to_phrase")


async def _counts() -> tuple[int, int]:
    async with AsyncSession(get_engine()) as db:
        runs = await db.scalar(select(func.count()).select_from(TransformRun))
        jobs = await db.scalar(select(func.count()).select_from(TransformJob))
    return int(runs or 0), int(jobs or 0)


async def _agent_adds(gid: str, value: str) -> None:
    """Como `mcp/rastro_mcp/tools_write.py`: `submit_ops` con `author_kind = agent`."""
    async with AsyncSession(get_engine()) as db:
        version = await db.scalar(select(Graph.version).where(Graph.id == uuid.UUID(gid)))
        entity = {"tmp_id": "t0", "type_id": "rastro.DNSName", "value": value}
        await submit_ops(
            db, uuid.UUID(gid), int(version or 0),
            [OpIn(uuid.uuid4(), "add_entities", {"entities": [entity]})],
            catalog=app.state.catalog, author="agent:root", author_kind="agent",
        )  # fmt: skip
        await db.commit()


async def test_agent_entities_do_not_fire_but_human_ones_do(
    admin: Client, treg: TransformRegistry
) -> None:
    ctx = ctx_for(treg)
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    await enabled_machine(admin, gid, TO_PHRASE)
    await tick(ctx)
    assert await _counts() == (0, 0)
    await _agent_adds(gid, "agente.ejemplo.com")
    await tick(ctx)
    assert await _counts() == (0, 0)  # ni transform_runs ni trabajos
    await add_dns(admin, gid, "persona.ejemplo.com")
    await tick(ctx)
    runs, jobs = await _counts()
    assert runs == 1 and jobs == 1  # solo la entidad de la persona
