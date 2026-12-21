"""Revocación de los tokens personales (F7 · E1; REQUIREMENTS F7-02; docs/api/F7.md §1.4).

Cambiar la contraseña, desactivar al usuario y cualquier cierre de todas sus sesiones revocan
todos sus tokens (fila marcada, motivo y auditoría), y revocar cancela sus solicitudes pendientes.
"""

import uuid
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.agents import tokens
from rastro_api.db.agent_models import AgentRequest, AgentToken
from rastro_api.db.base import get_engine
from rastro_api.db.models import User
from rastro_api.main import app
from tests.conftest import PASSWORD, AuditReader, MakeClient
from tests.graph_api_helpers import new_graph


async def _token(username: str, scope: str = "read_write") -> tuple[str, uuid.UUID]:
    async with AsyncSession(get_engine(), expire_on_commit=False) as db:
        user = await db.scalar(select(User).where(User.username == username))
        assert user is not None
        created = await tokens.create(db, user, name="t", scope=scope, days=7)
        await db.commit()
        return created.raw, created.token.id


async def _state(tid: uuid.UUID) -> tuple[datetime | None, str | None]:
    async with AsyncSession(get_engine()) as db:
        tok = await db.get(AgentToken, tid)
        assert tok is not None
        return tok.revoked_at, tok.revoked_reason


async def _valid(raw: str) -> bool:
    async with AsyncSession(get_engine()) as db:
        return await tokens.authenticate(db, app.state.redis, raw) is not None


async def test_password_change_revokes_all_tokens(
    make_user: MakeClient, audit_log: AuditReader
) -> None:
    ana = await make_user("ana")
    (raw1, t1), (raw2, t2) = await _token("ana"), await _token("ana", "read")
    r = await ana.post(
        "/api/auth/password",
        json={"current_password": PASSWORD, "new_password": "otra-clave-larga-2"},
    )
    assert r.status_code == 204, r.text
    for tid in (t1, t2):
        at, reason = await _state(tid)
        assert at is not None and reason == "password_change"
    assert not await _valid(raw1) and not await _valid(raw2)
    entries = await audit_log(action="agent_token.revoked")
    assert sorted(e["details"]["token_id"] for e in entries) == sorted([str(t1), str(t2)])
    assert all(e["details"]["reason"] == "password_change" for e in entries)
    # un token nuevo, creado tras el cambio, sí vale
    raw3, _ = await _token("ana")
    assert await _valid(raw3)


async def test_disabling_user_revokes_tokens(
    admin: httpx.AsyncClient, make_user: MakeClient
) -> None:
    await make_user("bea")
    raw, tid = await _token("bea")
    uid = (await admin.get("/api/users/lookup", params={"username": "bea"})).json()["id"]
    r = await admin.patch(f"/api/users/{uid}", json={"disabled": True})
    assert r.status_code == 200, r.text
    assert (await _state(tid))[1] == "user_disabled"
    assert not await _valid(raw)


async def test_role_change_closes_sessions_and_revokes_tokens(
    admin: httpx.AsyncClient, make_user: MakeClient
) -> None:
    await make_user("cris")
    raw, tid = await _token("cris")
    uid = (await admin.get("/api/users/lookup", params={"username": "cris"})).json()["id"]
    r = await admin.patch(f"/api/users/{uid}", json={"role": "viewer"})
    assert r.status_code == 200, r.text
    assert (await _state(tid))[1] == "sessions_closed"
    assert not await _valid(raw)


async def test_other_users_tokens_are_untouched(make_user: MakeClient) -> None:
    ana = await make_user("ana")
    await make_user("dani")
    _, mine = await _token("ana")
    raw_other, other = await _token("dani")
    r = await ana.post(
        "/api/auth/password",
        json={"current_password": PASSWORD, "new_password": "otra-clave-larga-2"},
    )
    assert r.status_code == 204
    assert (await _state(mine))[0] is not None
    assert (await _state(other))[0] is None
    assert await _valid(raw_other)


async def test_revoke_cancels_pending_requests_only(admin: httpx.AsyncClient) -> None:
    case_id, graph_id = await new_graph(admin)
    _, tid = await _token("root")
    async with AsyncSession(get_engine(), expire_on_commit=False) as db:
        root = await db.scalar(select(User).where(User.username == "root"))
        assert root is not None

        def req(status: str) -> AgentRequest:
            return AgentRequest(
                token_id=tid,
                user_id=root.id,
                graph_id=uuid.UUID(graph_id),
                case_id=uuid.UUID(case_id),
                kind="transform",
                params={},
                reasons=["personal_data"],
                status=status,
                expires_at=datetime.now(UTC) + timedelta(minutes=15),
            )

        pending, done = req("pending"), req("rejected")
        db.add_all([pending, done])
        await db.commit()
        tok = await db.get(AgentToken, tid)
        assert tok is not None
        await tokens.revoke(db, tok, actor="root", reason="admin")
        await db.commit()
    async with AsyncSession(get_engine()) as db:
        p = await db.get(AgentRequest, pending.id)
        d = await db.get(AgentRequest, done.id)
        assert p is not None and d is not None
        assert p.status == "cancelled" and p.error_code == "token_revoked"
        assert p.decided_at is not None
        assert d.status == "rejected"


async def test_cli_reset_mfa_revokes_tokens() -> None:
    from rastro_api.cli import reset_mfa

    raw, tid = await _token("root")
    async with AsyncSession(get_engine(), expire_on_commit=False) as db:  # como `get_db`
        assert await reset_mfa(db, app.state.redis, "root")
    assert (await _state(tid))[1] == "sessions_closed"
    assert not await _valid(raw)
