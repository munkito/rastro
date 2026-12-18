"""Pruebas adversariales SSRF (2/2): redirecciones, allow, proxies, tamano, secretos y rate."""

import gzip
import logging
import traceback

import httpx
import pytest

from rastro_api.core.transforms.http import BlockedAddress, SafeClient, parse_rate
from tests.ssrf_adv_support import (
    LOCAL,
    SECRET,
    Canary,
    FakeResolver,
    attempt,
    redirect,
    refused,
    reply,
    words,
)

pytest_plugins = ["tests.ssrf_adv_support"]


@pytest.fixture(autouse=True)
def clean() -> None:
    """Anula el autouse del conftest: sin Postgres ni Redis."""


# --------------------------------------------------------------------------- redirecciones


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
@pytest.mark.parametrize(
    "loc",
    words(
        "http://10.0.0.1/ http://169.254.169.254/latest/meta-data/ http://[::1]/ "
        "http://192.168.1.1/ http://[::ffff:a00:1]/ http://[64:ff9b::a00:1]/ "
        "http://2130706434/ http://0x7f.2/ http://0.0.0.0/"
    ),
)
async def test_redirect_to_blocked_literal(status: int, loc: str, a: Canary) -> None:
    a.respond = redirect(loc, status)
    resp, exc = await attempt(a.url(), allow=["127.0.0.1/32"])
    assert resp is None and refused(exc, httpx.ConnectError), repr(exc)
    assert len(a.hits) == 1


async def test_redirect_reports_blocked_host(a: Canary) -> None:
    a.respond = redirect("http://10.0.0.1/")
    _, exc = await attempt(a.url(), allow=["127.0.0.1/32"])
    assert isinstance(exc, BlockedAddress) and exc.host == "10.0.0.1"


@pytest.mark.parametrize("kind", words("abs scheme_relative decimal hostname"))
async def test_redirect_to_other_local_canary_not_in_allow(kind: str, a: Canary, b: Canary) -> None:
    loc = {
        "abs": f"http://127.0.0.2:{b.port}/",
        "scheme_relative": f"//127.0.0.2:{b.port}/x",
        "decimal": f"http://2130706434:{b.port}/",
        "hostname": f"http://evil.example:{b.port}/",
    }[kind]
    a.respond = redirect(loc)
    res = FakeResolver({"evil.example": ["127.0.0.2"]})
    resp, exc = await attempt(a.url(), allow=["127.0.0.1/32"], resolver=res)
    assert resp is None and refused(exc, httpx.ConnectError)
    assert b.hits == [], "una redireccion alcanzo un destino no permitido"


async def test_post_307_redirect_to_blocked_keeps_body_away(a: Canary, b: Canary) -> None:
    a.respond = redirect(f"http://127.0.0.2:{b.port}/", 307)
    async with SafeClient(allow=["127.0.0.1/32"], retries=0, timeout=3.0) as client:
        with pytest.raises(BlockedAddress):
            await client.post(a.url(), json={"token": SECRET})
    assert b.hits == []


async def test_redirect_allowed_to_allowed_follows(a: Canary, b: Canary) -> None:
    """Control positivo: dentro de allow, la redireccion se sigue."""
    a.respond = redirect(f"http://127.0.0.2:{b.port}/dest")
    resp, exc = await attempt(a.url(), allow=LOCAL)
    assert exc is None and resp is not None and resp.status_code == 200
    assert [h["path"] for h in b.hits] == ["/dest"]


async def test_redirect_chain_longer_than_max_redirects(a: Canary) -> None:
    a.respond = lambda p, _h: reply(302, {"Location": f"/{int(p.strip('/') or 0) + 1}"}, b"")
    resp, exc = await attempt(a.url("/0"), allow=LOCAL, max_redirects=3)
    assert resp is None and isinstance(exc, httpx.TooManyRedirects), repr(exc)
    assert len(a.hits) <= 4  # 1 peticion + 3 saltos, ni uno mas


async def test_redirect_loop_terminates(a: Canary) -> None:
    a.respond = redirect("/")
    resp, exc = await attempt(a.url(), allow=LOCAL)  # max_redirects=5 por defecto
    assert resp is None and isinstance(exc, httpx.TooManyRedirects)
    assert len(a.hits) <= 6


# --------------------------------------------------------------------------- allow


async def test_default_allow_blocks_loopback(a: Canary) -> None:
    resp, exc = await attempt(a.url())
    assert resp is None and isinstance(exc, BlockedAddress)
    assert a.hits == []


async def test_allow_of_other_range_does_not_unblock(a: Canary) -> None:
    _resp, exc = await attempt(a.url(), allow=["10.0.0.0/8", "192.168.0.0/16"])
    assert isinstance(exc, BlockedAddress) and a.hits == []


async def test_allow_single_host_does_not_unblock_neighbour(a: Canary, b: Canary) -> None:
    _resp, exc = await attempt(b.url(), allow=["127.0.0.1/32"])
    assert isinstance(exc, BlockedAddress) and b.hits == []


@pytest.mark.parametrize("bad", ["not-a-cidr", "127.0.0.1/99", "300.0.0.0/8", ""])
async def test_invalid_allow_entry_fails_closed(bad: str, a: Canary) -> None:
    try:
        client = SafeClient(allow=[bad], retries=0, timeout=3.0)
    except ValueError:
        return  # rechazar al construir es cerrado
    async with client:
        with pytest.raises(Exception):  # noqa: B017 - cualquier fallo vale, nunca exito
            await client.get(a.url())
    assert a.hits == []


# --------------------------------------------------------------------------- proxies


@pytest.mark.parametrize("var", words("HTTP_PROXY http_proxy ALL_PROXY all_proxy HTTPS_PROXY"))
async def test_environment_proxies_are_ignored(
    var: str, monkeypatch: pytest.MonkeyPatch, a: Canary, b: Canary
) -> None:
    monkeypatch.setenv(var, a.url())
    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.delenv("no_proxy", raising=False)
    resp, exc = await attempt(b.url(), allow=LOCAL)
    assert exc is None and resp is not None
    assert len(b.hits) == 1
    assert a.hits == [], "la peticion paso por el proxy del entorno"


async def test_proxy_env_cannot_bypass_block(
    monkeypatch: pytest.MonkeyPatch, a: Canary, b: Canary
) -> None:
    monkeypatch.setenv("HTTP_PROXY", a.url())
    _resp, exc = await attempt(b.url())
    assert isinstance(exc, BlockedAddress)
    assert a.hits == [] and b.hits == []


# --------------------------------------------------------------------------- tamano


def assert_capped(resp: httpx.Response | None, exc: BaseException | None, cap: int) -> None:
    if exc is not None:
        assert isinstance(exc, Exception) and not isinstance(
            exc, (AttributeError, TypeError, KeyError)
        ), repr(exc)
    else:
        assert resp is not None and len(resp.content) <= cap


async def test_response_larger_than_max_bytes_is_capped(a: Canary) -> None:
    a.respond = lambda _p, _h: reply(body=b"A" * 500_000)
    resp, exc = await attempt(a.url(), allow=LOCAL, max_bytes=10_000)
    assert_capped(resp, exc, 10_000)


async def test_response_exactly_within_cap_is_ok(a: Canary) -> None:
    a.respond = lambda _p, _h: reply(body=b"A" * 5_000)
    resp, exc = await attempt(a.url(), allow=LOCAL, max_bytes=10_000)
    assert exc is None and resp is not None and len(resp.content) == 5_000


async def test_endless_chunked_stream_is_cut_off() -> None:
    c = await Canary(stream_forever=True).start()
    try:
        resp, exc = await attempt(c.url(), allow=LOCAL, max_bytes=65_536, timeout=10.0)
        assert_capped(resp, exc, 65_536)
        assert c.sent < 10_000_000, f"el cliente siguio leyendo ({c.sent} bytes)"
    finally:
        await c.stop()


async def test_gzip_bomb_respects_cap_after_decoding(a: Canary) -> None:
    bomb = gzip.compress(b"\0" * 8_000_000)
    a.respond = lambda _p, _h: reply(headers={"Content-Encoding": "gzip"}, body=bomb)
    resp, exc = await attempt(a.url(), allow=LOCAL, max_bytes=100_000)
    assert_capped(resp, exc, 100_000)


async def test_lying_content_length_does_not_hang_or_overflow(a: Canary) -> None:
    a.respond = lambda _p, _h: reply(headers={"Content-Length": str(10**12)}, body=b"x" * 100)
    resp, exc = await attempt(a.url(), allow=LOCAL, max_bytes=10_000)
    assert_capped(resp, exc, 10_000)


# --------------------------------------------------------------------------- secretos


def full_text(exc: BaseException) -> str:
    return "".join(traceback.format_exception(exc)) + repr(exc) + str(exc) + repr(exc.args)


async def secret_attempts(a: Canary, b: Canary) -> list[BaseException]:
    """Provoca varios errores distintos enviando X-Api-Key con el secreto."""
    errors: list[BaseException] = []
    hdr = {"X-Api-Key": SECRET, "Authorization": f"Bearer {SECRET}"}
    res = FakeResolver({"evil.example": ["10.0.0.1"], "bad.example": []})

    async def run(client: SafeClient, url: str) -> None:
        try:
            await client.get(url, headers=hdr, params={"q": "1"})
        except Exception as exc:
            errors.append(exc)

    async with SafeClient(
        resolver=res, retries=1, timeout=2.0, max_redirects=1, max_bytes=100
    ) as c:
        await run(c, a.url())  # bloqueado por defecto
        await run(c, f"http://evil.example:{a.port}/")
        await run(c, f"http://bad.example:{a.port}/")
        await run(c, "ftp://127.0.0.1/")
        await run(c, "file:///etc/passwd")
    async with SafeClient(allow=["127.0.0.1/32"], retries=0, max_redirects=1, max_bytes=100) as c:
        a.respond = redirect(f"http://127.0.0.2:{b.port}/")
        await run(c, a.url())  # redireccion bloqueada
        a.respond = redirect("/")
        await run(c, a.url())  # demasiadas redirecciones
        a.respond = lambda _p, _h: reply(body=b"B" * 5_000)
        await run(c, a.url())  # tamano excedido
    return errors


async def test_secret_header_never_appears_in_exceptions(a: Canary, b: Canary) -> None:
    errors = await secret_attempts(a, b)
    assert len(errors) >= 7
    for exc in errors:
        assert SECRET not in full_text(exc), f"fuga en {type(exc).__name__}"


async def test_secret_header_never_appears_in_logs(
    caplog: pytest.LogCaptureFixture, a: Canary, b: Canary
) -> None:
    caplog.set_level(logging.DEBUG)
    await secret_attempts(a, b)
    assert SECRET not in caplog.text


# --------------------------------------------------------------------------- parse_rate


@pytest.mark.parametrize(
    "spec",
    [
        "0/s",
        "-1/s",
        "abc",
        "10/d",
        "",
        "/s",
        "10/",
        "10",
        "a/s",
        "10/x",
        "10/s/s",
        "nan/s",
        "inf/s",
        " ",
        "-0/s",
        "0/0",
        "10//s",
        "1,5/s",
        "None",
        "20 /s/",
        "20/ss",
    ],
)
def test_parse_rate_garbage_raises_value_error(spec: str) -> None:
    with pytest.raises(ValueError):
        parse_rate(spec)


def test_parse_rate_valid() -> None:
    assert parse_rate("20/s") == (20, 1.0)
    assert parse_rate("1/s") == (1, 1.0)


@pytest.mark.parametrize("spec", ["0/s", "-1/s", "abc", "10/d"])
def test_safeclient_rejects_bad_rate_limit(spec: str) -> None:
    with pytest.raises(ValueError):
        SafeClient(rate_limit=spec, rate_key="adv")
