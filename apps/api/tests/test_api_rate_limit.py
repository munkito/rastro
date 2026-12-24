"""F8-05: límite de peticiones a la API por sesión y por IP, con 429 y `Retry-After`."""

from collections.abc import Iterator

import pytest

from rastro_api.settings import get_settings
from tests.conftest import ADMIN, Client, login


@pytest.fixture
def limits(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    # el resto de la suite corre sin límite (conftest); aquí, uno pequeño y una ventana propia
    monkeypatch.setenv("RASTRO_API_RATE_PER_MIN", "5")
    monkeypatch.setenv("RASTRO_API_RATE_PER_IP_MIN", "12")
    get_settings.cache_clear()
    yield
    monkeypatch.undo()
    get_settings.cache_clear()


@pytest.fixture(autouse=True)
async def _clean_counters() -> None:
    from rastro_api.main import app

    keys = (
        [k async for k in app.state.redis.scan_iter("rl:*")] if hasattr(app.state, "redis") else []
    )
    if keys:
        await app.state.redis.delete(*keys)


async def test_session_limit_gives_429_with_retry_after(limits: None) -> None:
    c = await login(*ADMIN)  # el login no cuenta para la sesión (aún no la tiene)
    codes = [(await c.get("/api/cases")).status_code for _ in range(6)]
    assert codes[:5] == [200] * 5
    r = await c.get("/api/cases")
    assert r.status_code == 429 and r.json() == {"detail": "too_many_requests"}
    assert 1 <= int(r.headers["retry-after"]) <= 60
    await c.aclose()


async def test_sessions_count_apart_and_ip_limit_caps_all(limits: None, anon: Client) -> None:
    a = await login(*ADMIN)
    b = await login(*ADMIN)
    for _ in range(5):  # cada sesión llega justo a su tope (5): cuentan por separado
        assert (await a.get("/api/cases")).status_code == 200
    for _ in range(5):
        assert (await b.get("/api/cases")).status_code == 200
    # 2 logins + 10 consultas = 12 desde la misma IP (su tope): otra petición sin sesión ya no entra
    r = await anon.get("/api/auth/me")
    assert r.status_code == 429 and "retry-after" in r.headers
    await a.aclose()
    await b.aclose()


async def test_anonymous_limited_by_ip_and_health_exempt(limits: None, anon: Client) -> None:
    codes = [(await anon.get("/api/auth/me")).status_code for _ in range(13)]
    assert 429 in codes and codes.index(429) == 12
    assert (await anon.get("/api/health")).status_code == 200


async def test_zero_disables(monkeypatch: pytest.MonkeyPatch, anon: Client) -> None:
    monkeypatch.setenv("RASTRO_API_RATE_PER_MIN", "0")
    monkeypatch.setenv("RASTRO_API_RATE_PER_IP_MIN", "0")
    get_settings.cache_clear()
    try:
        codes = [(await anon.get("/api/auth/me")).status_code for _ in range(30)]
        assert 429 not in codes
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()
