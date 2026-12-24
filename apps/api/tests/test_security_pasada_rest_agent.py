"""Pista 28 del escaneo de F8 (24/12/2026): una propuesta del agente que pasa la comprobación de
`purged_at` mientras la purga tiene el grafo y el caso bloqueados no puede quedar pendiente (con
su texto libre) en el caso ya purgado."""

import asyncio
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.db.base import get_engine
from tests import agent_request_support
from tests.agent_request_support import graph_with, new_token, propose_error
from tests.conftest import Client

reg = agent_request_support.reg  # fixture
pytestmark = pytest.mark.usefixtures("reg")


async def test_proposal_racing_a_purge_is_refused(admin: Client) -> None:
    raw = await new_token()
    case_id, gid, ids = await graph_with(admin, "rastro.Domain", "ejemplo.com")
    async with AsyncSession(get_engine()) as purge:
        # lo que hace la purga: grafos y después caso, bloqueados, y el caso marcado
        await purge.execute(text("SELECT id FROM graphs WHERE id = :g FOR UPDATE"),
                            {"g": uuid.UUID(gid)})  # fmt: skip
        await purge.execute(
            text("UPDATE cases SET purged_at = now(), status = 'archived' WHERE id = :c"),
            {"c": uuid.UUID(case_id)},
        )
        task = asyncio.create_task(
            propose_error(raw, gid, "demo.x.personal", ids, reason="nombre de una persona")
        )
        await asyncio.sleep(1.0)  # la propuesta ya leyó el caso sin purgar y espera al cerrojo
        await purge.commit()
    assert await asyncio.wait_for(task, 30) == "case_purged"
    async with AsyncSession(get_engine()) as db:
        n = await db.scalar(
            text("SELECT count(*) FROM agent_requests WHERE case_id = :c"),
            {"c": uuid.UUID(case_id)},
        )
    assert n == 0
