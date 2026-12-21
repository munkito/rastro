"""Topes del agente en Redis (F7 · E1; F7-PLAN §1.6; docs/api/F7-mcp.md §5)."""

import uuid

import pytest

from rastro_api.core.agents import limits
from rastro_api.main import app
from rastro_api.settings import get_settings


async def test_calls_per_token_are_capped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "agent_rate_per_min", 3)
    tok, other = uuid.uuid4(), uuid.uuid4()
    for _ in range(3):
        await limits.check_call(app.state.redis, tok)
    with pytest.raises(limits.RateLimited) as err:
        await limits.check_call(app.state.redis, tok)
    assert err.value.code == "rate_limited"
    assert 1 <= err.value.retry_after <= 60
    await limits.check_call(app.state.redis, other)  # cada token tiene su contador


async def test_writes_have_their_own_lower_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "agent_write_rate_per_min", 2)
    tok = uuid.uuid4()
    await limits.check_call(app.state.redis, tok, write=True)
    await limits.check_call(app.state.redis, tok, write=True)
    with pytest.raises(limits.RateLimited):
        await limits.check_call(app.state.redis, tok, write=True)
    await limits.check_call(app.state.redis, tok)  # las de lectura siguen


async def test_default_caps_match_the_plan() -> None:
    s = get_settings()
    assert (s.agent_rate_per_min, s.agent_write_rate_per_min, s.agent_max_pending) == (60, 20, 5)
    assert limits.MAX_PENDING_PER_USER == 20
    assert limits.AUTH_FAILURES_PER_MIN == 10
    assert limits.MAX_ENTITIES_PER_PROPOSAL == 100
    assert limits.MAX_ENTITIES_PER_ADD == 500
    assert limits.EXPORT_INLINE_MAX_BYTES == 1024 * 1024
    assert limits.TEXT_MAX_CHARS == 2000


async def test_auth_failures_block_the_ip_bucket() -> None:
    redis = app.state.redis
    assert not await limits.ip_blocked(redis, "203.0.113.5")
    for _ in range(limits.AUTH_FAILURES_PER_MIN):
        await limits.auth_failed(redis, "203.0.113.5")
    assert await limits.ip_blocked(redis, "203.0.113.5")
    assert not await limits.ip_blocked(redis, "203.0.113.6")
    # IPv6: el bloque /64 entero comparte contador
    for _ in range(limits.AUTH_FAILURES_PER_MIN):
        await limits.auth_failed(redis, "2001:db8:1:2::1")
    assert await limits.ip_blocked(redis, "2001:db8:1:2::ffff")
    assert not await limits.ip_blocked(redis, "2001:db8:1:3::1")


async def test_auth_failure_audit_at_most_once_a_minute_per_ip() -> None:
    redis = app.state.redis
    assert await limits.should_audit_auth_failure(redis, "198.51.100.1")
    assert not await limits.should_audit_auth_failure(redis, "198.51.100.1")
    assert await limits.should_audit_auth_failure(redis, "198.51.100.2")
