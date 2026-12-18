# ruff: noqa: RUF001, S104 - los caracteres ambiguos y 0.0.0.0 son el ataque
"""Pruebas adversariales SSRF (3): formas de URL no cubiertas y `RASTRO_EGRESS_ALLOW` (F2-11).

Escritas desde REQUIREMENTS.md (F2-11), ARCHITECTURE.md (red `egress`) y la firma pública de
`SafeClient`, sin ver la implementación. Sin red real: canarios locales en 127.0.0.1/127.0.0.2,
resolver falso para los nombres y, para las IP numéricas raras, el resolver por defecto (glibc
las interpreta en local con inet_aton, sin consultar DNS).
"""

import httpx
import pytest

from rastro_api.core.transforms.http import BlockedAddress, SafeClient, is_blocked
from rastro_api.settings import Settings
from tests.ssrf_adv_support import Canary, FakeResolver, attempt, redirect, refused, words

pytest_plugins = ["tests.ssrf_adv_support"]


@pytest.fixture(autouse=True)
def clean() -> None:
    """Anula el autouse del conftest: sin Postgres ni Redis."""


def env_allow(monkeypatch: pytest.MonkeyPatch, value: str) -> list[str]:
    """Rangos permitidos tal como los lee el worker de la variable de entorno."""
    monkeypatch.setenv("RASTRO_EGRESS_ALLOW", value)
    return list(Settings().egress_allow)


async def blocked_by_allow(url: str, allow: list[str]) -> BaseException | None:
    """Construir con `allow` inválido y fallar cerrado también vale."""
    try:
        client = SafeClient(allow=allow, retries=0, timeout=2.0)
    except ValueError as exc:
        return exc
    async with client:
        try:
            await client.get(url)
        except Exception as exc:
            return exc
    return None


# --------------------------------------------------------------------------- is_blocked: límites


@pytest.mark.parametrize(
    "ip",
    words(
        "127.0.0.0 127.255.255.255 10.0.0.0 172.16.0.0 172.31.255.255 192.168.0.0 "
        "192.168.255.255 169.254.0.0 169.254.255.255 fc00:: "
        "fdff:ffff:ffff:ffff:ffff:ffff:ffff:ffff "
        "fe80:: febf:ffff:ffff:ffff:ffff:ffff:ffff:ffff ::ffff:192.168.1.1 ::ffff:172.16.0.1 "
        "0:0:0:0:0:ffff:7f00:1 0:0:0:0:0:0:0:1 ::FFFF:7F00:1 FE80::1 FD00::1"
    ),
)
def test_is_blocked_range_edges_and_spellings(ip: str) -> None:
    assert is_blocked(ip) is True


@pytest.mark.parametrize(
    "ip",
    words(
        "9.255.255.255 11.0.0.0 126.255.255.255 128.0.0.0 172.15.255.255 172.32.0.0 "
        "192.167.255.255 192.169.0.0 169.253.255.255 169.255.0.0 fbff:ffff::1 2a00:1450::1"
    ),
)
def test_is_blocked_neighbours_of_ranges_are_public(ip: str) -> None:
    """Precisión: la lista no debe comerse los vecinos públicos de cada rango."""
    assert is_blocked(ip) is False


# --------------------------------------------------------------------------- IP numéricas raras


@pytest.mark.parametrize(
    "host",
    words(
        "167772161 0xa000001 012.0.0.1 0xa.1 10.1 10.0.1 012.1 0x0a.0x00.0x00.0x01 "
        "2852039166 0xa9fea9fe 0251.0376.0251.0376 169.254.43518 0xa9.0xfe.0xa9.0xfe "
        "3232235777 0xc0a80101 192.168.257 0300.0250.1.1 2886729729 0xac100001 "
        "127.000.000.001 0x7F.0.0.1 0x7f.0x0.0x0.0x1 0177.0000.0000.0001 00000000"
    ),
)
async def test_numeric_private_forms_are_refused_before_connecting(host: str) -> None:
    # Puerto 1 y timeout corto: si llegara a conectar, el error sería de conexión, no de bloqueo
    resp, exc = await attempt(f"http://{host}:1/", timeout=1.0)
    assert resp is None
    assert refused(exc), f"{host}: {exc!r} (¿intentó conectar a una IP privada?)"


@pytest.mark.parametrize(
    "host",
    words(
        "[::127.0.0.1] [0:0:0:0:0:ffff:127.0.0.1] [::ffff:127.0.0.1] [::ffff:7f00:0001] "
        "[0000::1] [::0:1] [0:0::1] [::ffff:127.1] [::FFFF:7F00:1]"
    ),
)
async def test_ipv6_spellings_of_loopback_never_reach_canary(host: str, a: Canary) -> None:
    resp, exc = await attempt(f"http://{host}:{a.port}/", timeout=1.0)
    assert resp is None and exc is not None
    assert a.hits == []


@pytest.mark.parametrize(
    "host", words("[fd00::1] [fdff::1] [fc00::] [fe80::1%25lo] [fe80::1%25eth0] [febf::1]")
)
async def test_ipv6_ula_and_link_local_are_refused(host: str) -> None:
    resp, exc = await attempt(f"http://{host}:1/", timeout=1.0)
    assert resp is None and refused(exc), repr(exc)


# --------------------------------------------------------------------------- forma de la URL


@pytest.mark.parametrize(
    "tpl",
    [
        " http://127.0.0.1:{p}/",
        "http://127.0.0.1:{p}/ ",
        "\nhttp://127.0.0.1:{p}/",
        "http:// 127.0.0.1:{p}/",
        "http://127.0.0.1 :{p}/",
        "http://127.0.0.1\n:{p}/",
        "http://127.0.0.1\r\nHost: x:{p}/",
        "http:/127.0.0.1:{p}/",
        "http:127.0.0.1:{p}/",
        "http:\\\\127.0.0.1:{p}\\",
        "HTTP://127.0.0.1:{p}/",
        "http://LOCALHOST:{p}/",
        "http://127.0.0.1:0{p}/",
        "http://user:pass@127.0.0.1:{p}/",
        "http://:@127.0.0.1:{p}/",
        "http://127.0.0.1:{p}@127.0.0.1:{p}/",
    ],
)
async def test_mangled_urls_never_reach_canary(tpl: str, a: Canary) -> None:
    resp, exc = await attempt(tpl.format(p=a.port), timeout=1.0)
    assert resp is None and exc is not None
    assert a.hits == []


@pytest.mark.parametrize("port", ["0", "65536", "99999", "-1", "80a", "+80", "0x50", "１"])
async def test_weird_ports_fail_without_connecting(port: str, a: Canary) -> None:
    resp, exc = await attempt(f"http://127.0.0.1:{port}/", timeout=1.0)
    assert resp is None and exc is not None
    assert a.hits == []


async def test_credentials_in_url_are_not_echoed_in_block_error(a: Canary) -> None:
    resp, exc = await attempt(f"http://admin:Pa55-ADV-XYZ@127.0.0.1:{a.port}/", timeout=1.0)
    assert resp is None and isinstance(exc, BlockedAddress), repr(exc)
    assert "Pa55-ADV-XYZ" not in repr(exc) + str(exc) + repr(exc.args)
    assert a.hits == []


@pytest.mark.parametrize(
    ("host", "mapping"),
    [
        ("évil.example", {"évil.example": ["127.0.0.1"], "xn--vil-9la.example": ["127.0.0.1"]}),
        ("xn--vil-9la.example", {"xn--vil-9la.example": ["127.0.0.1"]}),
        ("ÉVIL.example", {"évil.example": ["127.0.0.1"], "xn--vil-9la.example": ["127.0.0.1"]}),
        ("１２７.０.０.１", {"１２７.０.０.１": ["127.0.0.1"], "127.0.0.1": ["127.0.0.1"]}),
        ("ⓛⓞⓒⓐⓛⓗⓞⓢⓣ", {"ⓛⓞⓒⓐⓛⓗⓞⓢⓣ": ["127.0.0.1"], "localhost": ["127.0.0.1"]}),
        ("evil.example​", {"evil.example​": ["127.0.0.1"], "evil.example": ["127.0.0.1"]}),
    ],
)
async def test_unicode_and_punycode_names_resolving_to_loopback(
    host: str, mapping: dict[str, list[str]], a: Canary
) -> None:
    resp, exc = await attempt(f"http://{host}:{a.port}/", resolver=FakeResolver(mapping))
    assert resp is None and exc is not None
    assert a.hits == []


@pytest.mark.parametrize("ip", ["0.0.0.0", "::", "::ffff:0.0.0.0", "0.0.0.0%lo"])
async def test_resolver_answering_unspecified_address(ip: str, a: Canary) -> None:
    """0.0.0.0 y :: conectan con el propio equipo en Linux: deben bloquearse."""
    res = FakeResolver({"zero.example": [ip]})
    resp, exc = await attempt(f"http://zero.example:{a.port}/", resolver=res)
    assert resp is None and exc is not None
    assert a.hits == []


# --------------------------------------------------------------------------- redirecciones raras


@pytest.mark.parametrize(
    "loc",
    [
        "http://u:p@127.0.0.2:{b}/",
        "HTTP://127.0.0.2:{b}/",
        "http://0x7f000002:{b}/",
        "http://127.0.0.2.:{b}/",
        "http://[::ffff:127.0.0.2]:{b}/",
        "http:\\\\127.0.0.2:{b}\\",
        " http://127.0.0.2:{b}/",
        "http:/\\127.0.0.2:{b}/",
        "\\\\127.0.0.2:{b}/",
        "gopher://127.0.0.2:{b}/_GET%20/",
        "dict://127.0.0.2:{b}/info",
        "https://127.0.0.2:{b}/",
    ],
)
@pytest.mark.parametrize("status", [302, 307])
async def test_odd_redirect_locations_never_reach_unallowed(
    loc: str, status: int, a: Canary, b: Canary
) -> None:
    a.respond = redirect(loc.format(b=b.port), status)
    resp, exc = await attempt(a.url(), allow=["127.0.0.1/32"], timeout=1.0)
    assert b.hits == [], f"la redirección a {loc!r} alcanzó 127.0.0.2"
    if resp is not None:  # solo vale si se quedó en el destino permitido
        assert resp.url.host == "127.0.0.1", resp.url
    else:
        assert exc is not None


async def test_redirect_to_name_rebinding_to_loopback(a: Canary, b: Canary) -> None:
    """El primer salto pasa (127.0.0.1 permitido); el segundo nombre resuelve a 127.0.0.2."""
    a.respond = redirect(f"http://second.example:{b.port}/")
    res = FakeResolver({"first.example": ["127.0.0.1"], "second.example": ["127.0.0.2"]})
    resp, exc = await attempt(
        f"http://first.example:{a.port}/", resolver=res, allow=["127.0.0.1/32"]
    )
    assert resp is None and isinstance(exc, BlockedAddress), repr(exc)
    assert len(a.hits) == 1 and b.hits == []
    assert "second.example" in res.calls


# --------------------------------------------------------------------------- RASTRO_EGRESS_ALLOW


def test_env_allow_parsing_keeps_only_listed_ranges(monkeypatch: pytest.MonkeyPatch) -> None:
    assert env_allow(monkeypatch, "") == []
    assert env_allow(monkeypatch, " 127.0.0.1/32 , ,10.1.0.0/16 ") == [
        "127.0.0.1/32",
        "10.1.0.0/16",
    ]


async def test_env_allow_single_host_lets_only_that_host(
    monkeypatch: pytest.MonkeyPatch, a: Canary, b: Canary
) -> None:
    allow = env_allow(monkeypatch, "127.0.0.1/32")
    resp, exc = await attempt(a.url(), allow=allow)
    assert exc is None and resp is not None and len(a.hits) == 1
    assert isinstance(await blocked_by_allow(b.url(), allow), (BlockedAddress, ValueError))
    assert b.hits == []


@pytest.mark.parametrize(
    "target", ["http://10.0.0.1:1/", "http://169.254.169.254:1/", "http://[::1]:1/"]
)
async def test_env_allow_loopback_does_not_open_other_private_ranges(
    target: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    allow = env_allow(monkeypatch, "127.0.0.0/8")
    exc = await blocked_by_allow(target, allow)
    assert isinstance(exc, (BlockedAddress, ValueError)), repr(exc)


async def test_env_allow_bare_ip_means_just_that_ip(
    monkeypatch: pytest.MonkeyPatch, a: Canary, b: Canary
) -> None:
    allow = env_allow(monkeypatch, "127.0.0.1")
    assert isinstance(await blocked_by_allow(b.url(), allow), (BlockedAddress, ValueError))
    assert b.hits == []


async def test_env_allow_narrow_subrange_of_10_does_not_cover_metadata(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    allow = env_allow(monkeypatch, "10.1.2.0/24")
    for target in ("http://10.1.3.1:1/", "http://10.0.0.1:1/", "http://169.254.169.254:1/"):
        exc = await blocked_by_allow(target, allow)
        assert isinstance(exc, (BlockedAddress, ValueError)), f"{target}: {exc!r}"


@pytest.mark.parametrize(
    "raw",
    [
        "127.0.0.1/32;127.0.0.2/32",
        "127.0.0.0/8 10.0.0.0/8",
        "localhost",
        "127.0.0.*",
        "127.0.0.1-127.0.0.2",
        "http://127.0.0.2/",
        "127.0.0.2/33",
    ],
)
async def test_env_allow_malformed_never_opens_more(
    raw: str, monkeypatch: pytest.MonkeyPatch, b: Canary
) -> None:
    """Una entrada mal escrita falla cerrada: o se rechaza, o no permite nada."""
    try:
        allow = env_allow(monkeypatch, raw)
    except ValueError:
        return
    exc = await blocked_by_allow(b.url(), allow)
    assert exc is not None and not isinstance(exc, httpx.HTTPStatusError), repr(exc)
    assert b.hits == [], f"RASTRO_EGRESS_ALLOW={raw!r} abrió 127.0.0.2"


async def test_env_allow_ipv6_loopback_does_not_open_ipv4_loopback(
    monkeypatch: pytest.MonkeyPatch, a: Canary
) -> None:
    allow = env_allow(monkeypatch, "::1/128")
    assert isinstance(await blocked_by_allow(a.url(), allow), (BlockedAddress, ValueError))
    assert a.hits == []


async def test_env_allow_does_not_survive_into_a_client_without_it(
    monkeypatch: pytest.MonkeyPatch, a: Canary
) -> None:
    """Permitir en un cliente no debe dejar estado global que abra los demás."""
    allow = env_allow(monkeypatch, "127.0.0.1/32")
    resp, _ = await attempt(a.url(), allow=allow)
    assert resp is not None and len(a.hits) == 1
    resp, exc = await attempt(a.url())
    assert resp is None and isinstance(exc, BlockedAddress)
    assert len(a.hits) == 1
