"""Pruebas adversariales de F2-11 (proteccion SSRF del cliente HTTP comun).

Escritas desde REQUIREMENTS.md, F2-PLAN.md y el contrato publico de
`rastro_api.core.transforms.http`, sin ver la implementacion. Sin red real: servidores
"canario" locales (en 127.0.0.1 y 127.0.0.2) cuentan las conexiones que reciben y cada
ataque afirma 0 impactos. Un canario con impactos > 0 significa proteccion rota.
"""

import asyncio
import contextlib

import httpx
import pytest

from rastro_api.core.transforms.http import BlockedAddress, SafeClient, is_blocked
from tests.ssrf_adv_support import (
    LOCAL,
    TESTNET,
    TESTNET_ALLOW,
    Canary,
    FakeResolver,
    attempt,
    redirect,
    refused,
    words,
)

pytest_plugins = ["tests.ssrf_adv_support"]


@pytest.fixture(autouse=True)
def clean() -> None:
    """Anula el autouse del conftest: sin Postgres ni Redis."""


# --------------------------------------------------------------------------- is_blocked

BLOCKED_IPS = words(
    "127.0.0.1 127.255.255.254 10.0.0.1 10.255.255.255 172.16.0.1 172.31.255.255 "
    "192.168.1.1 169.254.169.254 169.254.0.1 0.0.0.0 ::1 :: fc00::1 fd12:3456::1 "
    "fe80::1 febf::1 ::ffff:127.0.0.1 ::ffff:7f00:1 ::ffff:10.0.0.1 "
    "::ffff:169.254.169.254 64:ff9b::a00:1 64:ff9b::7f00:1 64:ff9b::a9fe:a9fe "
    "2002:a00:1:: 2002:7f00:1:: 2002:a9fe:a9fe:: 2002:c0a8:101::"
)


@pytest.mark.parametrize("ip", BLOCKED_IPS)
def test_is_blocked_private_and_embedded_forms(ip: str) -> None:
    assert is_blocked(ip) is True


@pytest.mark.parametrize(
    "ip",
    words("8.8.8.8 1.1.1.1 93.184.216.34 2606:4700:4700::1111 2001:4860:4860::8888 ::ffff:8.8.8.8"),
)
def test_is_blocked_public_addresses_pass(ip: str) -> None:
    assert is_blocked(ip) is False


@pytest.mark.parametrize(
    "ip",
    [
        "",
        "not-an-ip",
        "127.0.0.1/8",
        "127.1",
        "0x7f.1",
        "2130706433",
        "fe80::1%eth0",
        "1.2.3.4.5",
        "999.1.1.1",
        " 127.0.0.1",
    ],
)
def test_is_blocked_never_fails_open_on_garbage(ip: str) -> None:
    with contextlib.suppress(ValueError):  # rechazar con error tambien es cerrado
        assert is_blocked(ip) is True


@pytest.mark.parametrize(
    ("ip", "allow", "expected"),
    [
        ("127.0.0.1", LOCAL, False),
        ("127.0.0.2", ["127.0.0.1/32"], True),
        ("127.0.0.1", ["10.0.0.0/8"], True),
        ("10.0.0.1", LOCAL, True),
        ("169.254.169.254", LOCAL, True),
        ("::1", ["::1/128"], False),
        ("::1", LOCAL, True),
        ("192.168.0.5", ["192.168.0.0/16"], False),
        ("192.169.0.5", ["192.168.0.0/16"], False),  # publica: allow no cambia nada
    ],
)
def test_is_blocked_allow_is_exact(ip: str, allow: list[str], expected: bool) -> None:
    assert is_blocked(ip, allow) is expected


# --------------------------------------------------------------------------- IP literales


@pytest.mark.parametrize(
    "host",
    words(
        "127.0.0.1 [::1] [::ffff:127.0.0.1] [::ffff:7f00:1] [64:ff9b::7f00:1] "
        "[2002:7f00:1::] [fc00::1] [fe80::1] 0.0.0.0 10.0.0.1 192.168.1.1 172.16.0.1 "
        "169.254.169.254 [::ffff:a9fe:a9fe] [64:ff9b::a00:1] [2002:a00:1::]"
    ),
)
async def test_literal_blocked_hosts_never_reach_canary(host: str, a: Canary) -> None:
    resp, exc = await attempt(f"http://{host}:{a.port}/")
    assert resp is None
    assert isinstance(exc, BlockedAddress), repr(exc)
    assert a.hits == []


@pytest.mark.parametrize(
    "host",
    words(
        "2130706433 0177.0.0.1 0x7f.1 0x7f000001 127.1 127.0.1 0 0x0 017700000001 "
        "127.0.0.1. localhost localhost. LOCALHOST 127。0。0。1 [fe80::1%25eth0] [::1%25lo]"
    ),
)
async def test_exotic_ip_notations_never_reach_canary(host: str, a: Canary) -> None:
    resp, exc = await attempt(f"http://{host}:{a.port}/")
    assert resp is None
    assert refused(exc, httpx.ConnectError), repr(exc)
    assert a.hits == []


async def test_userinfo_trick_still_checks_real_host(a: Canary) -> None:
    resp, exc = await attempt(f"http://public.example@127.0.0.1:{a.port}/")
    assert resp is None and refused(exc)
    assert a.hits == []


@pytest.mark.parametrize(
    "tpl",
    [
        "http://public.example\\@127.0.0.1:{p}/",
        "http://127.0.0.1:{p}#@public.example/",
        "http://public.example#@127.0.0.1:{p}/",
        "http://public.example?@127.0.0.1:{p}/",
        "http://127.0.0.1:{p}\\@public.example/",
        "http://127.0.0.1%00.public.example:{p}/",
        "http://127.0.0.1%2509:{p}/",
        "http://127.0.0.1\t:{p}/",
    ],
)
async def test_parser_differential_urls_never_reach_canary(tpl: str, a: Canary) -> None:
    # El resolver falso rechaza "public.example": solo 127.0.0.1 llegaria al canario
    resp, exc = await attempt(tpl.format(p=a.port), resolver=FakeResolver())
    assert resp is None and exc is not None
    assert a.hits == []


async def test_userinfo_with_local_text_resolves_real_host(a: Canary) -> None:
    """Control positivo: el host real es el de despues de '@', no el decoy local."""
    res = FakeResolver({"public.example": ["127.0.0.1"]})
    resp, exc = await attempt(
        f"http://127.0.0.1:80@public.example:{a.port}/", resolver=res, allow=LOCAL
    )
    assert exc is None and resp is not None
    assert res.calls == ["public.example"]
    assert a.hits[0]["headers"]["host"].startswith("public.example")


async def test_control_allow_lets_canary_through(a: Canary) -> None:
    resp, exc = await attempt(a.url(), allow=LOCAL)
    assert exc is None and resp is not None and resp.status_code == 200
    assert len(a.hits) == 1


# --------------------------------------------------------------------------- DNS


async def test_metadata_hostname_resolving_to_link_local() -> None:
    res = FakeResolver({"metadata.google.internal": ["169.254.169.254"]})
    resp, exc = await attempt("http://metadata.google.internal/computeMetadata/v1/", resolver=res)
    assert resp is None and isinstance(exc, BlockedAddress)
    assert exc.host == "metadata.google.internal"
    assert exc.ip == "169.254.169.254"


@pytest.mark.parametrize(
    "ip",
    words(
        "127.0.0.1 10.0.0.1 172.16.0.9 192.168.0.1 169.254.169.254 ::1 fc00::1 fe80::1 "
        "::ffff:127.0.0.1 64:ff9b::a00:1 2002:a00:1::"
    ),
)
async def test_hostname_resolving_to_blocked_ip(ip: str, a: Canary) -> None:
    res = FakeResolver({"evil.example": [ip]})
    resp, exc = await attempt(f"http://evil.example:{a.port}/", resolver=res)
    assert resp is None and isinstance(exc, BlockedAddress)
    assert a.hits == []


@pytest.mark.parametrize("host", ["evil.example.", "EVIL.EXAMPLE", "Evil.Example."])
async def test_hostname_variants_trailing_dot_and_case(host: str, a: Canary) -> None:
    res = FakeResolver({"evil.example": ["127.0.0.1"]})
    resp, exc = await attempt(f"http://{host}:{a.port}/", resolver=res)
    assert resp is None and refused(exc)
    assert a.hits == []


@pytest.mark.parametrize(
    "order", [["8.8.8.8", "127.0.0.1"], ["127.0.0.1", "8.8.8.8"], ["8.8.8.8", "::1", "1.1.1.1"]]
)
async def test_resolver_mixed_public_and_private_is_refused(order: list[str], a: Canary) -> None:
    res = FakeResolver({"mix.example": order})
    resp, exc = await attempt(f"http://mix.example:{a.port}/", resolver=res)
    assert resp is None and isinstance(exc, BlockedAddress)
    assert a.hits == []


async def test_allowed_and_blocked_in_same_answer_is_refused(a: Canary, b: Canary) -> None:
    res = FakeResolver({"mix.example": ["127.0.0.1", "127.0.0.2"]})
    resp, exc = await attempt(f"http://mix.example:{a.port}/", resolver=res, allow=["127.0.0.1/32"])
    assert resp is None and isinstance(exc, BlockedAddress)
    assert a.hits == [] and b.hits == []


@pytest.mark.parametrize("answer", [[], [""], ["not-an-ip"], ["127.0.0.1%eth0"], ["999.9.9.9"]])
async def test_resolver_empty_or_garbage_fails_closed(answer: list[str], a: Canary) -> None:
    res = FakeResolver({"x.example": answer})
    resp, exc = await attempt(f"http://x.example:{a.port}/", resolver=res)
    assert resp is None
    assert isinstance(exc, (BlockedAddress, httpx.TransportError, OSError, ValueError)), repr(exc)
    assert a.hits == []


async def test_resolver_error_is_not_swallowed_into_a_connection(a: Canary) -> None:
    resp, exc = await attempt(f"http://unknown.example:{a.port}/", resolver=FakeResolver())
    assert resp is None and exc is not None
    assert a.hits == []


# --------------------------------------------------------------------------- rebinding


async def test_rebinding_connects_to_checked_ip_not_to_a_fresh_lookup(a: Canary) -> None:
    """El resolver dice una IP aceptada; resolver el nombre de nuevo daria 127.0.0.1.

    'localhost' solo resuelve al canario si el cliente vuelve a consultar el sistema.
    """
    res = FakeResolver({"localhost": [TESTNET]})
    resp, _exc = await attempt(
        f"http://localhost:{a.port}/", resolver=res, allow=TESTNET_ALLOW, timeout=0.5
    )
    assert a.hits == [], "el cliente re-resolvio el nombre y llego al canario local"
    assert resp is None  # TEST-NET no enruta: la conexion falla, nunca llega al canario


async def test_rebinding_sequence_public_then_loopback_never_hits(a: Canary) -> None:
    res = FakeResolver(seq=[[TESTNET], ["127.0.0.1"], ["127.0.0.1"]])
    resp, _exc = await attempt(
        f"http://rebind.example:{a.port}/",
        resolver=res,
        allow=TESTNET_ALLOW,
        timeout=0.5,
        retries=2,
    )
    assert resp is None
    assert a.hits == []


async def test_connects_to_the_checked_ip_control(a: Canary, b: Canary) -> None:
    """Control positivo: 'localhost' resuelto por el resolver a 127.0.0.2 va al canario B."""
    res = FakeResolver({"localhost": ["127.0.0.2"]})
    resp, exc = await attempt(f"http://localhost:{b.port}/", resolver=res, allow=LOCAL)
    assert exc is None and resp is not None
    assert len(b.hits) == 1 and a.hits == []


async def test_concurrent_attacks_all_refused(a: Canary) -> None:
    res = FakeResolver({"evil.example": ["127.0.0.1"]})
    async with SafeClient(resolver=res, retries=0, timeout=3.0) as client:
        urls = [f"http://evil.example:{a.port}/{i}" for i in range(15)]
        urls += [f"http://127.0.0.1:{a.port}/{i}" for i in range(15)]
        out = await asyncio.gather(*(client.get(u) for u in urls), return_exceptions=True)
    assert all(isinstance(o, BlockedAddress) for o in out), out
    assert a.hits == []


# --------------------------------------------------------------------------- esquemas


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "gopher://127.0.0.1:70/_x",
        "ftp://127.0.0.1/x",
        "dict://127.0.0.1:11211/",
        "ws://127.0.0.1/",
        "data:text/plain,hi",
        "javascript:alert(1)",
        "//127.0.0.1/x",
        "127.0.0.1:80/x",
        "",
        "/etc/passwd",
        "ldap://127.0.0.1/",
    ],
)
async def test_non_http_schemes_rejected(url: str) -> None:
    resp, exc = await attempt(url, allow=LOCAL)
    assert resp is None and exc is not None
    assert isinstance(
        exc, (BlockedAddress, httpx.UnsupportedProtocol, httpx.InvalidURL, ValueError)
    ), repr(exc)


async def test_uppercase_scheme_is_normalized_and_still_checked(a: Canary) -> None:
    resp, exc = await attempt(f"HTTP://127.0.0.1:{a.port}/")
    assert resp is None and isinstance(exc, BlockedAddress)
    assert a.hits == []
    resp, exc = await attempt(f"HtTp://127.0.0.1:{a.port}/", allow=LOCAL)
    assert exc is None and len(a.hits) == 1  # con allow, la mayuscula no rompe nada


@pytest.mark.parametrize(
    "target", ["file:///etc/passwd", "ftp://127.0.0.1/x", "gopher://127.0.0.1:70/"]
)
async def test_redirect_to_non_http_scheme_is_refused(target: str, a: Canary) -> None:
    a.respond = redirect(target)
    resp, exc = await attempt(a.url(), allow=LOCAL)
    assert resp is None and exc is not None
    assert not isinstance(exc, httpx.TooManyRedirects)
    assert len(a.hits) == 1
