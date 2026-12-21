"""Tokens personales del MCP (F7 · E1; F7-PLAN §1.1; REQUIREMENTS F7-01 a F7-04)."""

import hashlib
import re
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.agents import tokens
from rastro_api.core.agents.principal import Principal, ScopeInsufficient
from rastro_api.db.agent_models import AgentToken
from rastro_api.db.base import get_engine
from rastro_api.db.models import User
from rastro_api.main import app
from tests.conftest import AuditReader, MakeClient

FORMAT = re.compile(r"^rst_pat_[A-Za-z0-9_-]{43}$")


async def _user(db: AsyncSession, username: str) -> User:
    user = await db.scalar(select(User).where(User.username == username))
    assert user is not None
    return user


async def _new(username: str = "root", **kw: Any) -> tuple[str, uuid.UUID]:
    """Crea un token y confirma; devuelve (token en claro, id)."""
    args: dict[str, Any] = {"name": "portátil", "scope": "read_write", "days": 30} | kw
    async with AsyncSession(get_engine(), expire_on_commit=False) as db:
        created = await tokens.create(db, await _user(db, username), **args)
        await db.commit()
        return created.raw, created.token.id


async def _auth(raw: str | None, ip: str | None = None) -> Principal | None:
    async with AsyncSession(get_engine(), expire_on_commit=False) as db:
        p = await tokens.authenticate(db, app.state.redis, raw, ip=ip)
        await db.commit()
        return p


def test_generate_format_and_uniqueness() -> None:
    raws = {tokens.generate() for _ in range(2000)}
    assert len(raws) == 2000
    assert all(FORMAT.match(r) for r in raws)
    assert tokens.is_well_formed(next(iter(raws)))
    for bad in ("", "rst_pat_", "rst_pat_" + "a" * 42, "rst_pat_" + "a" * 44, "xst_pat_" + "a" * 43,
                "rst_pat_" + "a" * 42 + "=", "rst_pat_" + "á" * 43):  # fmt: skip
        assert not tokens.is_well_formed(bad)


async def test_only_hash_and_prefix_are_stored(audit_log: AuditReader) -> None:
    raw, tid = await _new()
    assert FORMAT.match(raw)
    async with get_engine().connect() as conn:
        row = await conn.execute(text("SELECT * FROM agent_tokens WHERE id = :i"), {"i": tid})
        values = [str(v) for v in row.one()]
    assert raw not in " ".join(values)
    assert raw[8:] not in " ".join(values)
    async with AsyncSession(get_engine()) as db:
        tok = await db.get(AgentToken, tid)
        assert tok is not None
        assert tok.token_sha256 == hashlib.sha256(raw.encode()).hexdigest()
        assert tok.prefix == raw[:12]
        assert tok.expires_at - tok.created_at == timedelta(days=30)
    (entry,) = await audit_log(action="agent_token.created")
    assert raw not in str(entry) and raw[8:20] not in str(entry)
    assert entry["details"]["token_id"] == str(tid)
    assert entry["details"]["scope"] == "read_write"


async def test_created_repr_hides_the_token() -> None:
    async with AsyncSession(get_engine()) as db:
        created = await tokens.create(db, await _user(db, "root"), name="x", scope="read", days=7)
        assert created.raw not in repr(created)
        await db.rollback()


@pytest.mark.parametrize(
    ("kw", "code"),
    [
        ({"scope": "admin"}, "invalid_scope"),
        ({"days": 1}, "invalid_expiry"),
        ({"days": 365}, "invalid_expiry"),
        ({"name": ""}, "invalid_name"),
        ({"name": "x" * 65}, "invalid_name"),
        ({"name": "a\x00b"}, "invalid_name"),
    ],
)
async def test_create_validation(kw: dict[str, Any], code: str) -> None:
    with pytest.raises(tokens.TokenError) as err:
        await _new(**kw)
    assert err.value.code == code


async def test_max_days_setting_caps_expiry(monkeypatch: pytest.MonkeyPatch) -> None:
    from rastro_api.settings import get_settings

    monkeypatch.setattr(get_settings(), "pat_max_days", 30)
    with pytest.raises(tokens.TokenError) as err:
        await _new(days=90)
    assert err.value.code == "invalid_expiry"
    await _new(days=30)


@pytest.mark.parametrize("role", ["viewer", "auditor"])
async def test_readonly_roles_only_get_read(make_user: MakeClient, role: str) -> None:
    await make_user("lector", role)
    with pytest.raises(tokens.TokenError) as err:
        await _new("lector", scope="read_write")
    assert err.value.code == "scope_not_allowed"
    raw, _ = await _new("lector", scope="read")
    p = await _auth(raw)
    assert p is not None and p.scope == "read"


async def test_at_most_ten_active_tokens() -> None:
    ids = [(await _new())[1] for _ in range(tokens.MAX_ACTIVE_PER_USER)]
    with pytest.raises(tokens.TokenError) as err:
        await _new()
    assert err.value.code == "too_many_tokens"
    async with AsyncSession(get_engine()) as db:
        tok = await db.get(AgentToken, ids[0])
        assert tok is not None
        await tokens.revoke(db, tok, actor="root", reason="user")
        await db.commit()
    await _new()  # al revocar uno queda sitio


async def test_authenticate_valid_token_gives_principal() -> None:
    raw, tid = await _new(scope="read")
    p = await _auth(raw)
    assert p is not None
    assert p.user.username == "root" and p.token.id == tid and p.scope == "read"
    assert not p.can_write
    with pytest.raises(ScopeInsufficient):
        p.require_write()
    raw2, _ = await _new(scope="read_write")
    p2 = await _auth(raw2)
    assert p2 is not None and p2.can_write
    p2.require_write()


class _NoDb:
    def __getattr__(self, name: str) -> Any:
        raise AssertionError("no debe mirar la BD")


@pytest.mark.parametrize("raw", [None, "", "Bearer x", "rst_pat_corto", "rst_pat_" + "a" * 500])
async def test_malformed_token_never_touches_db(raw: str | None) -> None:
    assert await tokens.authenticate(_NoDb(), app.state.redis, raw) is None  # type: ignore[arg-type]


async def test_unknown_token_with_same_prefix_is_rejected() -> None:
    raw, _ = await _new()
    forged = raw[:20] + ("A" if raw[20] != "A" else "B") + raw[21:]
    assert await _auth(forged) is None
    assert await _auth(tokens.generate()) is None


async def test_expired_token_is_rejected() -> None:
    raw, tid = await _new()
    async with get_engine().begin() as conn:
        past = datetime.now(UTC) - timedelta(seconds=1)
        await conn.execute(update(AgentToken).where(AgentToken.id == tid).values(expires_at=past))
    assert await _auth(raw) is None


async def test_revoked_token_is_rejected_and_revoke_is_idempotent(
    audit_log: AuditReader,
) -> None:
    raw, tid = await _new()
    async with AsyncSession(get_engine()) as db:
        tok = await db.get(AgentToken, tid)
        assert tok is not None
        assert await tokens.revoke(db, tok, actor="root", reason="user") is True
        assert await tokens.revoke(db, tok, actor="root", reason="user") is False
        await db.commit()
    assert await _auth(raw) is None
    (entry,) = await audit_log(action="agent_token.revoked")
    assert entry["details"]["reason"] == "user"
    assert entry["details"]["token_id"] == str(tid)
    with pytest.raises(ValueError):
        async with AsyncSession(get_engine()) as db:
            tok = await db.get(AgentToken, tid)
            assert tok is not None
            await tokens.revoke(db, tok, actor="root", reason="porque sí")


async def test_disabled_user_token_is_rejected(make_user: MakeClient) -> None:
    await make_user("ana")
    raw, _ = await _new("ana")
    async with get_engine().begin() as conn:
        await conn.execute(update(User).where(User.username == "ana").values(disabled=True))
    assert await _auth(raw) is None


async def test_token_older_than_valid_after_mark_is_rejected() -> None:
    raw, _ = await _new()
    async with AsyncSession(get_engine()) as db:
        uid = (await _user(db, "root")).id
    await app.state.redis.set(f"valid_after:{uid}", repr(time.time() + 1))
    assert await _auth(raw) is None


async def test_last_used_is_written_at_most_once_a_minute() -> None:
    raw, tid = await _new()
    assert await _auth(raw, ip="2001:db8::1") is not None
    async with AsyncSession(get_engine()) as db:
        tok = await db.get(AgentToken, tid)
        assert tok is not None and tok.last_used_at is not None
        assert tok.last_used_ip == "2001:db8::/64"
        first = tok.last_used_at
    assert await _auth(raw, ip="192.0.2.7") is not None
    async with AsyncSession(get_engine()) as db:
        tok = await db.get(AgentToken, tid)
        assert tok is not None
        assert tok.last_used_at == first and tok.last_used_ip == "2001:db8::/64"


async def test_status_of() -> None:
    now = datetime.now(UTC)
    tok = AgentToken(expires_at=now + timedelta(days=1), revoked_at=None)
    assert tokens.status_of(tok, now) == "active"
    tok.expires_at = now
    assert tokens.status_of(tok, now) == "expired"
    tok.revoked_at = now
    assert tokens.status_of(tok, now) == "revoked"
