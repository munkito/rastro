"""Piezas comunes de las pruebas de solicitudes del agente (F7 · E3): transforms `demo`, tokens,
proponer como lo hará el MCP (E5) y aprobar como la web."""

import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.agents import requests, requests_run, tokens
from rastro_api.core.agents.principal import Principal
from rastro_api.core.audit.context import agent_actor
from rastro_api.core.transforms.registry import TransformRegistry
from rastro_api.db.agent_models import AgentRequest
from rastro_api.db.base import get_engine
from rastro_api.db.models import User
from rastro_api.main import app
from tests.conftest import Client
from tests.graph_api_helpers import add, new_graph, post_ok
from tests.transform_fixtures import demo_registry


@pytest.fixture
def reg(tmp_path: Path) -> Iterator[TransformRegistry]:
    old = app.state.transforms
    app.state.transforms = r = demo_registry(tmp_path)
    yield r
    app.state.transforms = old


async def new_token(username: str = "root", scope: str = "read_write") -> str:
    async with AsyncSession(get_engine(), expire_on_commit=False) as db:
        user = await db.scalar(select(User).where(User.username == username))
        assert user is not None
        created = await tokens.create(db, user, name="portátil", scope=scope, days=30)
        await db.commit()
        return created.raw


async def principal(db: AsyncSession, raw: str) -> Principal:
    p = await tokens.authenticate(db, app.state.redis, raw)
    assert p is not None
    return p


async def allow_agent(client: Client, case_id: str) -> None:
    """El acceso del agente está apagado por defecto (Q2): las pruebas lo encienden."""
    r = await client.patch(f"/api/cases/{case_id}", json={"agent_access": True})
    assert r.status_code == 200, r.text


async def graph_with(
    client: Client, type_id: str, *values: str, access: bool = True
) -> tuple[str, str, list[str]]:
    case_id, gid = await new_graph(client)
    if access:
        await allow_agent(client, case_id)
    res = await post_ok(client, gid, 0, add(*values, type_id=type_id))
    ids = [f["id"] for f in res["results"][0]["effects"] if f["kind"] == "id_map"]
    return case_id, gid, ids


async def propose(raw: str, gid: str, tid: str, ids: list[str], **kw: Any) -> requests.Proposal:
    """`run_transform` del MCP: contexto de agente, proponer, confirmar y encolar."""
    async with AsyncSession(get_engine(), expire_on_commit=False) as db:
        p = await principal(db, raw)
        with agent_actor(p.token.id, p.token.name, tool="run_transform"):
            out = await requests.propose_transform(
                db, app.state.redis, requests_run.RunDeps.from_state(app.state), p,
                graph_id=gid, transform_id=tid, entity_ids=ids, **kw,
            )  # fmt: skip
        await db.commit()
    await requests_run.dispatch(app.state.arq, out)
    return out


async def propose_machine(raw: str, gid: str, ref: str, ids: list[str], **kw: Any) -> Any:
    async with AsyncSession(get_engine(), expire_on_commit=False) as db:
        p = await principal(db, raw)
        with agent_actor(p.token.id, p.token.name, tool="run_machine"):
            out = await requests.propose_machine(
                db, app.state.redis, requests_run.RunDeps.from_state(app.state), p,
                graph_id=gid, machine_ref=ref, entity_ids=ids, **kw,
            )  # fmt: skip
        await db.commit()
    return out


async def propose_error(raw: str, gid: str, tid: str, ids: list[str], **kw: Any) -> str:
    with pytest.raises(requests.RequestError) as exc:
        await propose(raw, gid, tid, ids, **kw)
    return exc.value.code


async def row(request_id: uuid.UUID | str) -> AgentRequest:
    async with AsyncSession(get_engine()) as db:
        req = await db.get(AgentRequest, uuid.UUID(str(request_id)))
        assert req is not None
        return req


async def approve(client: Client, request_id: uuid.UUID | str) -> Any:
    return await client.post(f"/api/agent-requests/{request_id}/approve")


async def reject(client: Client, request_id: uuid.UUID | str) -> Any:
    return await client.post(f"/api/agent-requests/{request_id}/reject")
