"""F24 (escaneo del 24/12/2026): los WebSockets de /api/ws/* cuentan para el límite general."""

import pytest
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

from rastro_api.settings import get_settings
from tests.conftest import ADMIN, login
from tests.f5adv_runs_support import PUBLIC_ORIGIN, cookie_header, serving

NIL = "00000000-0000-0000-0000-000000000000"


@pytest.fixture(autouse=True)
async def _clean_counters() -> None:
    from rastro_api.main import app

    if hasattr(app.state, "redis"):
        keys = [k async for k in app.state.redis.scan_iter("rl:*")]
        if keys:
            await app.state.redis.delete(*keys)


async def _close_code(port: int, cookie: str) -> int:
    async with connect(
        f"ws://127.0.0.1:{port}/api/ws/runs/{NIL}",
        origin=None,
        additional_headers={"Cookie": cookie, "Origin": PUBLIC_ORIGIN},
    ) as ws:
        try:
            await ws.recv()
        except ConnectionClosed as exc:
            assert exc.rcvd is not None
            return exc.rcvd.code
    raise AssertionError("sin cierre")


async def test_el_handshake_ws_cuenta_y_se_corta_con_4429(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RASTRO_API_RATE_PER_MIN", "3")
    monkeypatch.setenv("RASTRO_API_RATE_PER_IP_MIN", "0")
    get_settings.cache_clear()
    try:
        c = await login(*ADMIN)
        cookie = cookie_header(c)
        async with serving() as port:
            codes = [await _close_code(port, cookie) for _ in range(5)]
        assert codes[:3] == [4404] * 3  # run inexistente: llega al manejador
        assert codes[3:] == [4429, 4429]  # límite de sesión agotado
        await c.aclose()
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()
