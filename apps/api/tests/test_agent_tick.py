"""Barrido `agent_tick` y ciclo completo de una solicitud con el worker en proceso (F7 · E3):
proponer → aprobar en la web → el worker ejecuta → el estado que verá el agente."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.agents import requests_view
from rastro_api.core.transforms.registry import TransformRegistry
from rastro_api.db.agent_models import AgentRequest, AgentToken
from rastro_api.db.base import get_engine
from rastro_api.main import app
from rastro_worker import agent_tick
from tests import agent_request_support
from tests.agent_request_support import (
    allow_agent,
    approve,
    graph_with,
    new_token,
    propose,
    propose_machine,
    row,
)
from tests.conftest import AuditReader, Client
from tests.machine_run_fixtures import ONE_RUN, case_of, create_machine, drain, graph_dns, wctx

reg = agent_request_support.reg  # fixture
pytestmark = pytest.mark.usefixtures("reg")


async def _status(rid: uuid.UUID | str) -> dict[str, object]:
    async with AsyncSession(get_engine()) as db:
        token = await db.scalar(select(AgentToken))
        assert token is not None
        out = await requests_view.agent_status(db, token.id, uuid.UUID(str(rid)))
        await db.commit()
        return out


async def test_tick_expires_due_requests(admin: Client) -> None:
    raw = await new_token()
    _, gid, ids = await graph_with(admin, "rastro.Domain", "ejemplo.com")
    old = (await propose(raw, gid, "demo.x.personal", ids)).request.id
    fresh = (await propose(raw, gid, "demo.x.personal", ids)).request.id
    async with AsyncSession(get_engine()) as db:
        past = datetime.now(UTC) - timedelta(minutes=1)
        await db.execute(update(AgentRequest).where(AgentRequest.id == old).values(expires_at=past))
        await db.commit()
    assert await agent_tick.run({"redis": app.state.redis}) == 1
    assert (await row(old)).status == "expired" and (await row(fresh)).status == "pending"
    assert await agent_tick.run({"redis": app.state.redis}) == 0


async def test_full_cycle_with_the_worker(
    admin: Client,
    reg: TransformRegistry,
    audit_log: AuditReader,
) -> None:
    raw = await new_token()
    _, gid, ids = await graph_with(admin, "rastro.Domain", "ejemplo.com")
    rid = (await propose(raw, gid, "demo.x.personal", ids, reason="ver correos")).request.id
    st = await _status(rid)
    assert st["status"] == "pending" and st["retry_after_seconds"] == 5 and st.get("run") is None
    assert (await approve(admin, rid)).json()["status"] == "approved"
    assert await drain(wctx(reg)) == 1
    st = await _status(rid)
    run = st["run"]
    assert isinstance(run, dict)
    assert run["status"] == "done" and run["finished"] == 1 and run["new_entities"] == 1
    state = (await admin.get(f"/api/graphs/{gid}/state")).json()
    assert "ana@ejemplo.com" in {e["value"] for e in state["entities"]}
    actions = {(e["action"], e["actor_kind"]) for e in await audit_log()}
    assert {("agent.request_created", "agent"), ("agent.request_approved", "user"),
            ("transform.run", "agent")} <= actions  # fmt: skip


async def test_machine_request_always_pending_and_launches_as_agent(
    admin: Client,
    reg: TransformRegistry,
    audit_log: AuditReader,
) -> None:
    raw = await new_token()
    ref = await create_machine(admin, ONE_RUN)
    gid, ids = await graph_dns(admin, "www.ejemplo.com")
    await allow_agent(admin, await case_of(gid))
    out = await propose_machine(raw, gid, ref, ids, reason="ampliar")
    req = await row(out.request.id)
    assert (req.status, req.kind, req.reasons) == ("pending", "machine", ["machine"])
    assert req.params["machine_ref"] == ref and len(req.params["definition_sha256"]) == 64
    d = (await admin.get(f"/api/agent-requests/{req.id}")).json()
    assert d["machine"]["ref"] == ref and d["transform"] is None
    assert d["confirm_steps"] == [] and d["disclaimers"] == []
    assert d["transform_name"] == "Un paso" and d["graph_name"] == "Grafo 1"
    r = await approve(admin, req.id)
    assert r.status_code == 200 and r.json()["status"] == "approved", r.text
    mrid = r.json()["machine_run_id"]
    run = (await admin.get(f"/api/machine-runs/{mrid}")).json()
    assert run["origin"] == "agent"
    [entry] = await audit_log(action="machine.run")
    assert entry["actor_kind"] == "agent" and entry["details"]["approved_by"] == "root"
    await drain(wctx(reg))
    st = await _status(req.id)
    mr = st["machine_run"]
    assert isinstance(mr, dict) and mr["id"] == mrid


async def test_machine_changed_since_proposal_is_stale(admin: Client) -> None:
    raw = await new_token()
    ref = await create_machine(admin, ONE_RUN)
    gid, ids = await graph_dns(admin, "www.ejemplo.com")
    await allow_agent(admin, await case_of(gid))
    rid = (await propose_machine(raw, gid, ref, ids)).request.id
    async with AsyncSession(get_engine()) as db:
        req = await db.get(AgentRequest, rid)
        assert req is not None
        req.params = {**req.params, "definition_sha256": "0" * 64}
        await db.commit()
    r = await approve(admin, rid)
    assert (r.json()["status"], r.json()["error_code"]) == ("failed", "request_stale")
