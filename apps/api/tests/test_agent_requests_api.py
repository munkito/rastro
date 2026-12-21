"""Rutas de las solicitudes del agente (F7 · E3; docs/api/F7.md §2): listar, ver, aprobar y
rechazar, solo el dueño, una vez, recomprobando todo."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.db.agent_models import AgentRequest
from rastro_api.db.base import get_engine
from rastro_api.db.transform_models import TransformRun
from rastro_api.main import app
from tests import agent_request_support
from tests.agent_request_support import (
    approve,
    graph_with,
    new_token,
    propose,
    reject,
    row,
)
from tests.conftest import AuditReader, Client, MakeClient, new_client
from tests.machine_run_fixtures import add_member

reg = agent_request_support.reg  # fixture
pytestmark = pytest.mark.usefixtures("reg")


async def _pending(admin: Client, tid: str = "demo.x.personal") -> tuple[str, str, list[str]]:
    raw = await new_token()
    case_id, gid, ids = await graph_with(admin, "rastro.Domain", "ejemplo.com")
    out = await propose(raw, gid, tid, ids, reason="Comprobar <b>filtraciones</b>")
    return str(out.request.id), case_id, ids


async def _runs() -> int:
    async with AsyncSession(get_engine()) as db:
        return int(await db.scalar(select(func.count()).select_from(TransformRun)) or 0)


async def test_list_and_detail(admin: Client) -> None:
    rid, case_id, ids = await _pending(admin)
    r = await admin.get("/api/agent-requests")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["pending"] == 1
    [item] = body["items"]
    assert item["id"] == rid and item["status"] == "pending" and item["entity_count"] == 1
    assert "entities" not in item and item["graph_name"] == "Grafo 1"
    assert item["transform_name"] == item["transform"]["display_name"]
    d = (await admin.get(f"/api/agent-requests/{rid}")).json()
    assert d["kind"] == "transform" and d["machine"] is None
    assert d["transform"]["id"] == "demo.x.personal" and d["transform"]["version"] == "1.0.0"
    assert d["entities"] == [{"id": ids[0], "type_id": "rastro.Domain", "value": "ejemplo.com"}]
    assert d["reasons"] == ["personal_data", "active"] and d["limit"] == 12
    assert d["reason_text"] == "Comprobar <b>filtraciones</b>"
    assert d["token"]["prefix"].startswith("rst_pat_") and "token_sha256" not in str(d)
    assert d["case_id"] == case_id and d["auto"] is False
    filtered = (await admin.get("/api/agent-requests", params={"status": "approved"})).json()
    assert filtered["items"] == [] and filtered["pending"] == 1
    bad = await admin.get("/api/agent-requests", params={"status": "nope"})
    assert bad.status_code == 422


async def test_approve_creates_the_run_as_agent(admin: Client, audit_log: AuditReader) -> None:
    rid, _, _ = await _pending(admin)
    r = await approve(admin, rid)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "approved" and body["run_id"] and body["decided_by"]
    run_id = body["run_id"]
    job = (await admin.get(f"/api/runs/{run_id}")).json()["jobs"][0]["id"]
    assert await app.state.redis.exists(f"arq:job:tj:{job}")
    [ok] = await audit_log(action="agent.request_approved")
    assert ok["actor_kind"] == "user" and ok["actor"] == "root"
    [run] = await audit_log(action="transform.run")
    assert run["actor_kind"] == "agent" and run["details"]["approved_by"] == "root"
    assert run["details"]["agent_request_id"] == rid
    # aprobar otra vez: 409 con el estado
    again = await approve(admin, rid)
    assert again.status_code == 409
    assert again.json() == {"detail": "request_not_pending", "status": "approved"}


async def test_reject(admin: Client, audit_log: AuditReader) -> None:
    rid, _, _ = await _pending(admin)
    r = await reject(admin, rid)
    assert r.status_code == 200 and r.json()["status"] == "rejected"
    assert (await approve(admin, rid)).status_code == 409
    assert await _runs() == 0
    [entry] = await audit_log(action="agent.request_rejected")
    assert entry["actor_kind"] == "user"


async def test_only_the_owner_sees_or_decides(admin: Client, make_user: MakeClient) -> None:
    rid, _, _ = await _pending(admin)
    other = await make_user("otra")
    assert (await other.get(f"/api/agent-requests/{rid}")).status_code == 404
    assert (await approve(other, rid)).status_code == 404
    assert (await reject(other, rid)).status_code == 404
    assert (await other.get("/api/agent-requests")).json() == {"items": [], "pending": 0}
    assert (await approve(admin, "no-es-un-id")).status_code == 404
    assert (await approve(admin, str(uuid.uuid4()))).status_code == 404
    assert (await row(rid)).status == "pending"


async def test_bearer_token_and_csrf_never_approve(admin: Client) -> None:
    raw = await new_token()
    _case_id, gid, ids = await graph_with(admin, "rastro.Domain", "ejemplo.com")
    rid = (await propose(raw, gid, "demo.x.personal", ids)).request.id
    async with new_client() as anon:
        r = await anon.post(
            f"/api/agent-requests/{rid}/approve", headers={"Authorization": f"Bearer {raw}"}
        )
        assert (r.status_code, r.json()["detail"]) == (401, "not_authenticated")
    no_csrf = await admin.post(f"/api/agent-requests/{rid}/approve", headers={"X-Rastro-CSRF": ""})
    assert no_csrf.status_code == 403
    assert (await row(rid)).status == "pending"


async def test_concurrent_approvals_make_one_run(admin: Client) -> None:
    rid, _, _ = await _pending(admin)
    results = await asyncio.gather(*(approve(admin, rid) for _ in range(5)))
    codes = sorted(r.status_code for r in results)
    assert codes == [200, 409, 409, 409, 409]
    assert await _runs() == 1


async def test_expired_or_cancelled_cannot_be_approved(admin: Client) -> None:
    rid, _, _ = await _pending(admin)
    async with AsyncSession(get_engine()) as db:
        past = datetime.now(UTC) - timedelta(seconds=1)
        await db.execute(update(AgentRequest).values(expires_at=past))
        await db.commit()
    r = await approve(admin, rid)
    assert r.status_code == 409 and r.json()["status"] == "expired"
    assert (await row(rid)).status == "expired"
    rid2, _, _ = await _pending(admin)
    async with AsyncSession(get_engine()) as db:
        await db.execute(
            update(AgentRequest).where(AgentRequest.id == uuid.UUID(rid2))
            .values(status="cancelled")
        )  # fmt: skip
        await db.commit()
    r = await approve(admin, rid2)
    assert r.status_code == 409 and r.json()["status"] == "cancelled"


async def test_failed_when_case_legal_basis_lapsed(admin: Client, audit_log: AuditReader) -> None:
    rid, case_id, _ = await _pending(admin)
    assert (
        await admin.patch(f"/api/cases/{case_id}", json={"review_date": "2020-01-01"})
    ).is_success
    r = await approve(admin, rid)
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["error_code"]) == ("failed", "legal_basis_required")
    assert await _runs() == 0
    [entry] = await audit_log(action="agent.request_failed")
    assert entry["details"]["error_code"] == "legal_basis_required"


async def test_failed_when_write_was_lost(admin: Client, make_user: MakeClient) -> None:
    ana = await make_user("ana")
    raw = await new_token("ana")
    _case_id, gid, ids = await graph_with(ana, "rastro.Domain", "ejemplo.com")
    rid = (await propose(raw, gid, "demo.x.personal", ids)).request.id
    await add_member(admin, gid, "root", "owner")  # que no quede sin dueño
    await add_member(admin, gid, "ana", "viewer")
    r = await approve(ana, rid)
    assert (r.json()["status"], r.json()["error_code"]) == ("failed", "forbidden")
    assert await _runs() == 0


async def test_stale_when_transform_changed(admin: Client) -> None:
    rid, _, _ = await _pending(admin)
    async with AsyncSession(get_engine()) as db:
        req = await db.get(AgentRequest, uuid.UUID(rid))
        assert req is not None
        req.params = {**req.params, "version": "0.9.0"}
        await db.commit()
    r = await approve(admin, rid)
    assert (r.json()["status"], r.json()["error_code"]) == ("failed", "request_stale")


async def test_disclaimer_accepted_by_the_person(admin: Client, audit_log: AuditReader) -> None:
    rid, _, _ = await _pending(admin, "demo.x.disclaimer")
    d = (await admin.get(f"/api/agent-requests/{rid}")).json()
    assert d["disclaimer"]["text"] == "Acepto las condiciones de la fuente"
    r = await approve(admin, rid)
    assert r.json()["status"] == "approved", r.text
    [acc] = await audit_log(action="transform.disclaimer_accepted")
    assert acc["actor_kind"] == "user"


async def test_approval_resolves_the_notification(admin: Client) -> None:
    rid, _, _ = await _pending(admin)
    notes = (await admin.get("/api/notifications", params={"unread": "true"})).json()
    assert notes["unread"] == 1 and notes["items"][0]["kind"] == "agent_request"
    await approve(admin, rid)
    notes = (await admin.get("/api/notifications")).json()
    assert notes["unread"] == 0
    assert notes["items"][0]["payload"]["status"] == "approved"


async def test_list_orders_pending_first_and_pages(admin: Client) -> None:
    raw = await new_token()
    _, gid, ids = await graph_with(admin, "rastro.Domain", "ejemplo.com")
    made: list[str] = []
    for _ in range(4):
        made.append(str((await propose(raw, gid, "demo.x.personal", ids)).request.id))
    await reject(admin, made[3])  # la más nueva deja de estar pendiente
    items: list[dict[str, Any]] = (await admin.get("/api/agent-requests")).json()["items"]
    assert [i["id"] for i in items] == [made[2], made[1], made[0], made[3]]
    page = (await admin.get("/api/agent-requests", params={"limit": 2})).json()["items"]
    rest = await admin.get("/api/agent-requests", params={"limit": 2, "before": page[-1]["id"]})
    assert [i["id"] for i in page + rest.json()["items"]] == [i["id"] for i in items]
