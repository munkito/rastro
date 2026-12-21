"""Contexto de auditoría del agente (F7 · E1; F7-PLAN §1.5): `record()` marca como agente lo que
se audita dentro de `agent_actor(...)`, sin cambiar la firma de los servicios."""

import asyncio
import uuid
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.audit.context import AgentActor, agent_actor, current_agent
from rastro_api.core.audit.log import record
from rastro_api.db.base import get_engine
from rastro_api.db.models import AuditEntry
from tests.conftest import AuditReader

TOKEN = uuid.uuid4()


def _entries(db: AsyncSession) -> list[AuditEntry]:
    return [o for o in db.new if isinstance(o, AuditEntry)]


async def test_without_context_record_is_unchanged(started_app: None) -> None:
    async with AsyncSession(get_engine()) as db:
        record(db, actor="ana", action="x.y", details={"a": 1})
        (e,) = _entries(db)
    assert e.actor_kind == "user"
    assert e.details == {"a": 1}
    assert current_agent() is None


async def test_with_context_user_entry_becomes_agent(started_app: None) -> None:
    req = uuid.uuid4()
    async with AsyncSession(get_engine()) as db:
        with agent_actor(TOKEN, "portátil", tool="search_entities", request_id=req) as actor:
            assert isinstance(actor, AgentActor)
            assert current_agent() == actor
            record(db, actor="ana", action="search.global", details={"hits": 3})
        (e,) = _entries(db)
    assert e.actor_kind == "agent"
    assert e.actor == "ana"
    assert e.details == {
        "hits": 3,
        "agent": {
            "token_id": str(TOKEN),
            "token_name": "portátil",
            "tool": "search_entities",
            "request_id": str(req),
        },
    }
    assert current_agent() is None


async def test_context_does_not_override_system_entries(started_app: None) -> None:
    async with AsyncSession(get_engine()) as db:
        with agent_actor(TOKEN, "t"):
            record(db, actor="worker", actor_kind="system", action="x.y")
        (e,) = _entries(db)
    assert e.actor_kind == "system"
    assert "agent" not in e.details


async def test_agent_details_cannot_be_forged_by_caller(started_app: None) -> None:
    async with AsyncSession(get_engine()) as db:
        with agent_actor(TOKEN, "real"):
            record(db, actor="ana", action="x.y", details={"agent": {"token_id": "falso"}})
        (e,) = _entries(db)
    assert e.details["agent"]["token_id"] == str(TOKEN)


async def test_context_is_reset_after_exception(started_app: None) -> None:
    try:
        with agent_actor(TOKEN, "t"):
            raise RuntimeError("x")
    except RuntimeError:
        pass
    assert current_agent() is None


async def test_nested_context_restores_outer(started_app: None) -> None:
    with agent_actor(TOKEN, "fuera", tool="a"):
        with agent_actor(TOKEN, "fuera", tool="b"):
            assert current_agent() is not None and current_agent().tool == "b"  # type: ignore[union-attr]
        assert current_agent() is not None and current_agent().tool == "a"  # type: ignore[union-attr]


async def test_context_does_not_leak_between_concurrent_tasks(started_app: None) -> None:
    gate = asyncio.Event()
    seen: dict[str, Any] = {}

    async def as_agent() -> None:
        with agent_actor(TOKEN, "agente", tool="t1"):
            gate.set()
            await asyncio.sleep(0.01)
            async with AsyncSession(get_engine()) as db:
                record(db, actor="ana", action="x.y")
                seen["agent"] = _entries(db)[0].actor_kind

    async def as_user() -> None:
        await gate.wait()  # corre mientras la otra tarea está dentro del contexto
        async with AsyncSession(get_engine()) as db:
            record(db, actor="bea", action="x.y")
            seen["user"] = _entries(db)[0].actor_kind
        seen["user_ctx"] = current_agent()

    await asyncio.gather(as_agent(), as_user())
    assert seen == {"agent": "agent", "user": "user", "user_ctx": None}


async def test_audit_api_filters_by_actor_kind_and_token(
    admin: httpx.AsyncClient, audit_log: AuditReader
) -> None:
    other = uuid.uuid4()
    async with AsyncSession(get_engine()) as db:
        record(db, actor="ana", action="f7.test")
        with agent_actor(TOKEN, "uno"):
            record(db, actor="ana", action="f7.test")
        with agent_actor(other, "dos"):
            record(db, actor="ana", action="f7.test")
        await db.commit()
    agents = await audit_log(action="f7.test", actor_kind="agent")
    assert len(agents) == 2 and all(e["actor_kind"] == "agent" for e in agents)
    users = await audit_log(action="f7.test", actor_kind="user")
    assert len(users) == 1
    mine = await audit_log(action="f7.test", token_id=str(TOKEN))
    assert [e["details"]["agent"]["token_name"] for e in mine] == ["uno"]
    r = await admin.get("/api/audit", params={"actor_kind": "robot"})
    assert r.status_code == 422
    r = await admin.get("/api/audit", params={"token_id": "no-uuid"})
    assert r.status_code in (404, 422)
