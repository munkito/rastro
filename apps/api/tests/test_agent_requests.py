"""Solicitudes del agente en el núcleo (F7 · E3; F7-PLAN §1.4; docs/api/F7.md §2): proponer con
comprobación en seco, auto-aprobación, topes de pendientes, caducidad y cancelación al revocar."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.agents import requests, tokens
from rastro_api.core.transforms import confirm, quota
from rastro_api.core.transforms.registry import TransformRegistry
from rastro_api.db.agent_models import AgentRequest, AgentToken
from rastro_api.db.base import get_engine
from rastro_api.db.notification_models import Notification
from rastro_api.db.transform_models import TransformJob, TransformRun, TransformSettings
from rastro_api.main import app
from tests import agent_request_support
from tests.agent_request_support import (
    graph_with,
    new_token,
    propose,
    propose_error,
    row,
)
from tests.conftest import AuditReader, Client, MakeClient

reg = agent_request_support.reg  # fixture
pytestmark = pytest.mark.usefixtures("reg")


async def _runs() -> int:
    async with AsyncSession(get_engine()) as db:
        return int(await db.scalar(select(func.count()).select_from(TransformRun)) or 0)


async def test_no_approval_needed_runs_at_once_and_audits_as_agent(
    admin: Client, audit_log: AuditReader
) -> None:
    raw = await new_token()
    _, gid, ids = await graph_with(admin, "rastro.DNSName", "www.ejemplo.com")
    out = await propose(raw, gid, "demo.x.dns_to_ip", ids, reason="resolver")
    req = await row(out.request.id)
    assert (req.status, req.auto, req.reasons) == ("approved", True, [])
    assert req.run_id is not None and req.decided_by is None
    assert await app.state.redis.exists(f"arq:job:tj:{out.job_ids[0]}")
    [created] = await audit_log(action="agent.request_created")
    assert created["actor_kind"] == "agent" and created["details"]["auto"] is True
    [run] = await audit_log(action="transform.run")
    assert run["actor_kind"] == "agent"
    assert run["details"]["agent"]["request_id"] == str(req.id)
    assert run["details"]["agent_request_id"] == str(req.id)


@pytest.mark.parametrize(
    ("tid", "reasons"),
    [
        ("demo.x.personal", ["personal_data", "active"]),
        ("demo.x.keyed", ["quota"]),
        ("demo.x.disclaimer", ["disclaimer"]),
    ],
)
async def test_reasons_leave_it_pending_and_nothing_queued(
    admin: Client, audit_log: AuditReader, tid: str, reasons: list[str]
) -> None:
    raw = await new_token()
    if tid == "demo.x.keyed":
        r = await admin.put("/api/admin/api-keys", json={"source_id": "demokey", "secret": "k"})
        assert r.status_code in (200, 204), r.text
    _, gid, ids = await graph_with(admin, "rastro.Domain", "ejemplo.com")
    out = await propose(raw, gid, tid, ids, reason="x")
    req = await row(out.request.id)
    assert (req.status, req.auto, req.reasons) == ("pending", False, reasons)
    assert out.job_ids == [] and await _runs() == 0
    ttl = req.expires_at - req.created_at
    assert timedelta(minutes=14) < ttl <= timedelta(minutes=15, seconds=5)
    # aviso en la campana, sin valores de entidades ni el motivo del agente
    async with AsyncSession(get_engine()) as db:
        [n] = (await db.scalars(select(Notification))).all()
    assert n.kind == "agent_request"
    assert n.payload["request_id"] == str(req.id) and n.payload["entity_count"] == 1
    assert n.payload["transform_id"] == tid and n.payload["reasons"] == reasons
    assert "ejemplo.com" not in str(n.payload) and "reason_text" not in n.payload
    [created] = await audit_log(action="agent.request_created")
    assert created["actor_kind"] == "agent" and created["details"]["reasons"] == reasons


async def test_optional_key_and_user_quota_count_as_quota(admin: Client) -> None:
    raw = await new_token()
    _, gid, ids = await graph_with(admin, "rastro.Domain", "ejemplo.com")
    # opcional sin clave: no gasta cuota, corre al momento
    out = await propose(raw, gid, "demo.x.optkey", ids)
    assert (await row(out.request.id)).auto is True
    async with AsyncSession(get_engine()) as db:
        db.add(TransformSettings(transform_id="demo.x.optkey", settings={}, user_daily_quota=50))
        await db.commit()
    out = await propose(raw, gid, "demo.x.optkey", ids)
    assert (await row(out.request.id)).reasons == ["quota"]


async def test_dry_run_checks_without_spending(admin: Client) -> None:
    raw = await new_token()
    _case_id, gid, ids = await graph_with(admin, "rastro.Domain", "ejemplo.com")
    async with AsyncSession(get_engine()) as db:
        db.add(TransformSettings(transform_id="demo.x.personal", settings={}, user_daily_quota=1))
        await db.commit()
    root = (await admin.get("/api/auth/me")).json()["id"]
    scope = f"user:{root}:demo.x.personal"
    await propose(raw, gid, "demo.x.personal", ids)
    assert await quota.usage(app.state.redis, scope) == {"day": 0, "month": 0}
    # la cuota ya gastada se mira en seco: la propuesta no cabe
    await quota.consume(app.state.redis, scope, daily=1, monthly=None)
    assert await propose_error(raw, gid, "demo.x.personal", ids) == "quota_exceeded"
    assert await quota.usage(app.state.redis, scope) == {"day": 1, "month": 1}


@pytest.mark.parametrize(
    ("tid", "kw", "code"),
    [
        ("demo.x.nada", {}, "not_found"),
        ("demo.x.personal", {"limit": 13}, "invalid_limit"),
        ("demo.x.personal", {"settings": {"otro": 1}}, "invalid_setting"),
    ],
)
async def test_impossible_proposals_fail_at_once(
    admin: Client, tid: str, kw: dict[str, object], code: str
) -> None:
    raw = await new_token()
    _, gid, ids = await graph_with(admin, "rastro.Domain", "ejemplo.com")
    assert await propose_error(raw, gid, tid, ids, **kw) == code
    async with AsyncSession(get_engine()) as db:
        assert await db.scalar(select(func.count()).select_from(AgentRequest)) == 0


async def test_legal_basis_and_key_checked_when_proposing(admin: Client) -> None:
    raw = await new_token()
    case_id, gid, ids = await graph_with(admin, "rastro.Domain", "ejemplo.com")
    assert await propose_error(raw, gid, "demo.x.keyed", ids) == "api_key_required"
    r = await admin.patch(f"/api/cases/{case_id}", json={"review_date": "2020-01-01"})
    assert r.status_code == 200
    assert await propose_error(raw, gid, "demo.x.personal", ids) == "legal_basis_required"


async def test_entity_count_and_permissions(admin: Client) -> None:
    raw = await new_token()
    _, gid, ids = await graph_with(admin, "rastro.Domain", "ejemplo.com")
    assert await propose_error(raw, gid, "demo.x.personal", []) == "invalid_entity_count"
    many = [str(uuid.uuid4()) for _ in range(101)]
    assert await propose_error(raw, gid, "demo.x.personal", many) == "invalid_entity_count"
    assert await propose_error(raw, str(uuid.uuid4()), "demo.x.personal", ids) == "not_found"
    _, gip, ips = await graph_with(admin, "rastro.IPv4Address", "192.0.2.1")
    assert await propose_error(raw, gip, "demo.x.personal", ips) == "not_applicable"
    read_only = await new_token(scope="read")
    assert await propose_error(read_only, gid, "demo.x.personal", ids) == "scope_insufficient"


async def test_agent_access_is_off_by_default_and_owner_only(
    admin: Client, make_user: MakeClient, audit_log: AuditReader
) -> None:
    raw = await new_token()
    case_id, gid, ids = await graph_with(admin, "rastro.Domain", "ejemplo.com", access=False)
    assert (await admin.get(f"/api/cases/{case_id}")).json()["agent_access"] is False
    assert await propose_error(raw, gid, "demo.x.personal", ids) == "agent_access_disabled"
    # un editor no lo cambia: es del dueño
    ed = await make_user("eddie")
    users = {u["username"]: u["id"] for u in (await admin.get("/api/users")).json()}
    r = await admin.put(f"/api/cases/{case_id}/members/{users['eddie']}", json={"role": "editor"})
    assert r.status_code == 200
    r = await ed.patch(f"/api/cases/{case_id}", json={"agent_access": True})
    assert (r.status_code, r.json()["detail"]) == (403, "forbidden")
    assert (await ed.patch(f"/api/cases/{case_id}", json={"tags": ["x"]})).status_code == 200
    r = await admin.patch(f"/api/cases/{case_id}", json={"agent_access": True})
    assert r.status_code == 200 and r.json()["agent_access"] is True
    [changed] = await audit_log(action="case.agent_access_changed")
    assert changed["details"] == {"agent_access": True} and changed["case_id"] == case_id
    rid = (await propose(raw, gid, "demo.x.personal", ids)).request.id
    # apagado después: la pendiente ya no se puede aprobar
    assert (await admin.patch(f"/api/cases/{case_id}", json={"agent_access": False})).is_success
    r = await admin.post(f"/api/agent-requests/{rid}/approve")
    assert (r.json()["status"], r.json()["error_code"]) == ("failed", "agent_access_disabled")


async def test_pending_caps_per_token_and_user(admin: Client) -> None:
    raw = await new_token()
    _, gid, ids = await graph_with(admin, "rastro.Domain", "ejemplo.com")
    for _ in range(5):
        await propose(raw, gid, "demo.x.personal", ids)
    assert await propose_error(raw, gid, "demo.x.personal", ids) == "too_many_pending_requests"
    # una que no pide aprobación sigue valiendo
    _, gid2, dns = await graph_with(admin, "rastro.DNSName", "www.ejemplo.com")
    assert (await propose(raw, gid2, "demo.x.dns_to_ip", dns)).request.auto is True
    # por usuario: 20 entre todos sus tokens
    others = [await new_token() for _ in range(3)]
    for t in others:
        for _ in range(5):
            await propose(t, gid, "demo.x.personal", ids)
    fourth = await new_token()
    assert await propose_error(fourth, gid, "demo.x.personal", ids) == "too_many_pending_requests"


async def test_expire_due_and_lazy_expiry(admin: Client, audit_log: AuditReader) -> None:
    raw = await new_token()
    _, gid, ids = await graph_with(admin, "rastro.Domain", "ejemplo.com")
    a = (await propose(raw, gid, "demo.x.personal", ids)).request.id
    b = (await propose(raw, gid, "demo.x.personal", ids)).request.id
    past = datetime.now(UTC) - timedelta(seconds=1)
    async with AsyncSession(get_engine()) as db:
        await db.execute(update(AgentRequest).values(expires_at=past))
        await db.commit()
    async with AsyncSession(get_engine()) as db:
        token = await db.scalar(select(AgentToken))
        assert token is not None
        got = await requests.get_for_token(db, token.id, a)  # perezosa al leer
        assert got.status == "expired"
        await db.commit()
    async with AsyncSession(get_engine()) as db:
        assert await requests.expire_due(db) == 1
        await db.commit()
    assert (await row(b)).status == "expired"
    entries = await audit_log(action="agent.request_expired")
    assert len(entries) == 2 and all(e["actor_kind"] == "system" for e in entries)
    async with AsyncSession(get_engine()) as db:
        notes = (await db.scalars(select(Notification))).all()
    assert all(n.read_at is not None and n.payload["status"] == "expired" for n in notes)


async def test_revoking_the_token_cancels_its_pending(
    admin: Client, audit_log: AuditReader
) -> None:
    raw = await new_token()
    keep = await new_token()
    _, gid, ids = await graph_with(admin, "rastro.Domain", "ejemplo.com")
    a = (await propose(raw, gid, "demo.x.personal", ids)).request.id
    b = (await propose(keep, gid, "demo.x.personal", ids)).request.id
    async with AsyncSession(get_engine()) as db:
        token = await db.scalar(select(AgentToken).where(AgentToken.prefix == raw[:12]))
        assert token is not None
        await tokens.revoke(db, token, actor="root", reason="user")
        await db.commit()
    req = await row(a)
    assert (req.status, req.error_code) == ("cancelled", "token_revoked")
    assert (await row(b)).status == "pending"
    [entry] = await audit_log(action="agent.request_cancelled")
    assert entry["target"] == str(a)
    async with AsyncSession(get_engine()) as db:
        note = await db.scalar(
            select(Notification).where(Notification.payload["request_id"].astext == str(a))
        )
    assert note is not None and note.payload["status"] == "cancelled" and note.read_at


async def test_get_for_token_only_sees_its_own(admin: Client) -> None:
    raw, other = await new_token(), await new_token()
    _, gid, ids = await graph_with(admin, "rastro.Domain", "ejemplo.com")
    req = (await propose(raw, gid, "demo.x.personal", ids)).request
    async with AsyncSession(get_engine()) as db:
        tok = await db.scalar(select(AgentToken).where(AgentToken.prefix == other[:12]))
        assert tok is not None
        with pytest.raises(requests.RequestError) as exc:
            await requests.get_for_token(db, tok.id, req.id)
    assert exc.value.code == "not_found"


def test_confirm_rule_shared_with_f5(reg: TransformRegistry) -> None:
    personal, keyed, optkey = (reg.get(t) for t in ("demo.x.personal", "demo.x.keyed",
                                                     "demo.x.optkey"))  # fmt: skip
    assert personal and keyed and optkey
    # F5: los códigos de siempre para los pasos de una machine
    assert confirm.step_reasons(keyed, set()) == ["api_key"]
    assert confirm.step_reasons(optkey, set()) == []
    assert confirm.step_reasons(optkey, {"demokey"}) == ["api_key"]
    assert confirm.step_reasons(personal, set()) == ["personal_data"]
    # F7: los del agente
    assert confirm.agent_reasons(personal, set(), user_quota=False, disclaimer_pending=False) == [
        "personal_data", "active"]  # fmt: skip
    assert confirm.agent_reasons(optkey, set(), user_quota=True, disclaimer_pending=True) == [
        "quota", "disclaimer"]  # fmt: skip


async def test_jobs_of_auto_run_exist(admin: Client) -> None:
    raw = await new_token()
    _, gid, ids = await graph_with(admin, "rastro.DNSName", "www.ejemplo.com")
    out = await propose(raw, gid, "demo.x.dns_to_ip", ids)
    async with AsyncSession(get_engine()) as db:
        jobs = (await db.scalars(select(TransformJob.id))).all()
    assert list(jobs) == out.job_ids
