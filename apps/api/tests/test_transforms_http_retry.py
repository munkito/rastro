"""`SafeClient` (F2-11): reintentos, rate limit, tope con respx y secretos (sin BD ni red)."""

from collections.abc import AsyncIterator

import httpx
import pytest
import respx

from rastro_api.core.transforms import http as http_mod
from rastro_api.core.transforms.http import BlockedAddress, ResponseTooLarge, SafeClient
from tests.test_transforms_http import fake_resolver


@pytest.fixture(autouse=True)
async def clean() -> AsyncIterator[None]:
    """Anula la fixture `clean` de conftest: estas pruebas no usan Postgres ni Redis."""
    yield


@pytest.fixture(autouse=True)
def fast_sleep(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """Sustituye la espera de reintentos y del rate limit; devuelve las esperas pedidas."""
    slept: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        slept.append(seconds)

    monkeypatch.setattr(http_mod, "_sleep", fake_sleep)
    return slept


# ---------------------------------------------------------------- reintentos (respx)


async def test_retry_on_503_honours_retry_after(fast_sleep: list[float]) -> None:
    with respx.mock(assert_all_called=True) as mock:
        route = mock.get("https://api.example.com/v1").mock(
            side_effect=[
                httpx.Response(503, headers={"Retry-After": "3"}),
                httpx.Response(429, headers={"Retry-After": "999"}),
                httpx.Response(200, json={"ok": True}),
            ]
        )
        async with SafeClient(retries=2) as c:
            r = await c.get("https://api.example.com/v1")
    assert r.json() == {"ok": True}
    assert route.call_count == 3
    assert fast_sleep == [3.0, 60.0]  # Retry-After con tope de 60 s


async def test_retry_exponential_backoff_and_gives_up(fast_sleep: list[float]) -> None:
    with respx.mock() as mock:
        route = mock.get("https://api.example.com/v1").mock(return_value=httpx.Response(502))
        async with SafeClient(retries=3) as c:
            r = await c.get("https://api.example.com/v1")
    assert r.status_code == 502  # tras agotar los reintentos se devuelve la última respuesta
    assert route.call_count == 4
    assert fast_sleep == [0.5, 1.0, 2.0]


async def test_retry_on_connect_error_and_timeout(fast_sleep: list[float]) -> None:
    with respx.mock() as mock:
        route = mock.post("https://api.example.com/q").mock(
            side_effect=[httpx.ConnectError("x"), httpx.ReadTimeout("y"), httpx.Response(200)]
        )
        async with SafeClient(retries=2) as c:
            r = await c.post("https://api.example.com/q", json={"a": 1})
    assert r.status_code == 200
    assert route.call_count == 3
    assert route.calls[0].request.content == b'{"a":1}'


async def test_no_retry_on_client_errors(fast_sleep: list[float]) -> None:
    with respx.mock() as mock:
        route = mock.get("https://api.example.com/v1").mock(return_value=httpx.Response(404))
        async with SafeClient(retries=2) as c:
            r = await c.get("https://api.example.com/v1")
    assert r.status_code == 404
    assert route.call_count == 1
    assert fast_sleep == []


async def test_respx_redirect_to_literal_private_ip_blocked() -> None:
    with respx.mock() as mock:
        mock.get("https://api.example.com/r").mock(
            return_value=httpx.Response(302, headers={"Location": "http://169.254.169.254/"})
        )
        async with SafeClient() as c:
            with pytest.raises(BlockedAddress):
                await c.get("https://api.example.com/r")


async def test_max_bytes_with_respx() -> None:
    with respx.mock() as mock:
        mock.get("https://api.example.com/big").mock(
            return_value=httpx.Response(200, content=b"z" * 2048)
        )
        async with SafeClient(max_bytes=1024) as c:
            with pytest.raises(ResponseTooLarge) as exc:
                await c.get("https://api.example.com/big")
    assert "api.example.com" in str(exc.value)


# ---------------------------------------------------------------- rate limit


async def test_rate_limit_spacing_with_fake_clock(
    monkeypatch: pytest.MonkeyPatch, fast_sleep: list[float]
) -> None:
    monkeypatch.setattr(http_mod, "_monotonic", lambda: 100.0)
    with respx.mock() as mock:
        mock.get("https://api.example.com/").mock(return_value=httpx.Response(200))
        async with SafeClient(rate_limit="2/s") as c:
            for _ in range(4):
                await c.get("https://api.example.com/")
    assert fast_sleep == [0.5, 1.0]  # ráfaga de 2 y luego una cada 0,5 s


async def test_rate_key_shares_bucket_between_instances(
    monkeypatch: pytest.MonkeyPatch, fast_sleep: list[float]
) -> None:
    monkeypatch.setattr(http_mod, "_monotonic", lambda: 200.0)
    with respx.mock() as mock:
        mock.get("https://api.example.com/").mock(return_value=httpx.Response(200))
        a = SafeClient(rate_limit="1/m", rate_key="fuente-compartida-test")
        b = SafeClient(rate_limit="1/m", rate_key="fuente-compartida-test")
        solo = SafeClient(rate_limit="1/m")
        await a.get("https://api.example.com/")
        await b.get("https://api.example.com/")
        await solo.get("https://api.example.com/")
        for c in (a, b, solo):
            await c.aclose()
    assert fast_sleep == [60.0]


# ---------------------------------------------------------------- secretos


async def test_secret_header_never_in_exception_text() -> None:
    secret = "TESTSECRET123"
    resolver = fake_resolver({"interno.test": ["10.0.0.7"]})
    async with SafeClient(resolver=resolver, retries=0) as c:
        for url in (
            "http://interno.test/?k=v",
            "http://127.0.0.1/",
            "ftp://x.test/",
            "http://no-existe.test/",
        ):
            with pytest.raises(Exception) as exc:
                await c.get(url, headers={"X-Api-Key": secret})
            assert secret not in str(exc.value)
            assert secret not in repr(exc.value)
            assert secret not in repr(exc.value.args)
