"""Cliente HTTP común `SafeClient` (F2-11): SSRF, fijación de IP, reintentos y límites (sin BD).

Ninguna prueba sale a la red: los nombres se resuelven con un resolvedor falso, las
respuestas externas las simula respx y las conexiones reales van a un servidor local en
127.0.0.1 que solo se alcanza con `allow=["127.0.0.0/8"]`.
"""

import asyncio
import ssl
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable
from typing import Any

import httpcore
import httpx
import pytest

from rastro_api.core.transforms import http as http_mod
from rastro_api.core.transforms.http import (
    BlockedAddress,
    ResponseTooLarge,
    SafeClient,
    is_blocked,
    parse_rate,
)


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


Resolver = Callable[[str, int], Awaitable[list[str]]]


def fake_resolver(table: dict[str, list[str]], calls: list[str] | None = None) -> Resolver:
    async def resolve(host: str, port: int) -> list[str]:
        if calls is not None:
            calls.append(host)
        if host not in table:
            raise OSError(f"sin registro para {host}")
        return table[host]

    return resolve


PUBLIC = "93.184.216.34"

BLOCKED_V4 = [
    "0.0.0.1",
    "10.1.2.3",
    "100.64.0.1",
    "127.0.0.1",
    "127.255.255.254",
    "169.254.169.254",
    "172.16.0.1",
    "172.31.255.255",
    "192.0.0.8",
    "192.168.1.1",
    "198.18.0.1",
    "198.19.255.255",
    "224.0.0.1",
    "239.255.255.250",
    "240.0.0.1",
    "255.255.255.255",
]
BLOCKED_V6 = [
    "::",
    "::1",
    "fc00::1",
    "fd12:3456::1",
    "fe80::1",
    "ff02::1",
    "::ffff:127.0.0.1",
    "::ffff:10.0.0.1",
    "64:ff9b::a9fe:a9fe",  # NAT64 de 169.254.169.254
    "64:ff9b::c0a8:0101",  # NAT64 de 192.168.1.1
    "2002:0a00:0001::1",  # 6to4 de 10.0.0.1
    "2002:7f00:0001::",  # 6to4 de 127.0.0.1
]


# ---------------------------------------------------------------- funciones puras


@pytest.mark.parametrize("ip", BLOCKED_V4 + BLOCKED_V6)
def test_is_blocked_ranges(ip: str) -> None:
    assert is_blocked(ip)


@pytest.mark.parametrize(
    "ip", [PUBLIC, "8.8.8.8", "2606:4700:4700::1111", "::ffff:8.8.8.8", "64:ff9b::808:808"]
)
def test_is_blocked_allows_public(ip: str) -> None:
    assert not is_blocked(ip)


def test_is_blocked_rejects_garbage_and_scoped() -> None:
    assert is_blocked("no-es-una-ip")
    assert is_blocked("")
    assert is_blocked("fe80::1%eth0")


def test_allow_overrides_block_only_for_its_range() -> None:
    assert not is_blocked("10.1.2.3", allow=["10.0.0.0/8"])
    assert is_blocked("10.1.2.3", allow=["192.168.0.0/16"])
    assert not is_blocked("::ffff:10.1.2.3", allow=["10.0.0.0/8"])
    assert not is_blocked("fd00::5", allow=["fd00::/8"])


def test_parse_rate_valid() -> None:
    assert parse_rate("20/s") == (20, 1.0)
    assert parse_rate("1/s") == (1, 1.0)
    assert parse_rate("60/m") == (60, 60.0)
    assert parse_rate("1000/h") == (1000, 3600.0)
    assert parse_rate(" 5 / s ") == (5, 1.0)


@pytest.mark.parametrize("spec", ["", "20", "0/s", "-1/s", "x/s", "20/d", "20/", "/s", "1.5/s"])
def test_parse_rate_invalid(spec: str) -> None:
    with pytest.raises(ValueError):
        parse_rate(spec)


def test_constructor_validates_allow_and_rate() -> None:
    with pytest.raises(ValueError):
        SafeClient(allow=["no-es-cidr"])
    with pytest.raises(ValueError):
        SafeClient(rate_limit="mucho")


# ---------------------------------------------------------------- bloqueo sin red


@pytest.mark.parametrize("ip", BLOCKED_V4 + BLOCKED_V6)
async def test_literal_ip_urls_blocked(ip: str) -> None:
    host = f"[{ip}]" if ":" in ip else ip
    async with SafeClient(resolver=fake_resolver({})) as c:
        with pytest.raises(BlockedAddress) as exc:
            await c.get(f"http://{host}/latest/meta-data/")
    assert exc.value.ip is not None


async def test_hostname_resolving_to_private_blocked() -> None:
    calls: list[str] = []
    resolver = fake_resolver({"interno.test": ["10.0.0.7"]}, calls)
    async with SafeClient(resolver=resolver, retries=2) as c:
        with pytest.raises(BlockedAddress) as exc:
            await c.get("https://interno.test/")
    assert exc.value.host == "interno.test"
    assert exc.value.ip == "10.0.0.7"
    assert calls == ["interno.test"]  # nunca se reintenta tras un bloqueo


async def test_hostname_mixed_public_and_private_blocked() -> None:
    resolver = fake_resolver({"mixto.test": [PUBLIC, "169.254.169.254"]})
    async with SafeClient(resolver=resolver) as c:
        with pytest.raises(BlockedAddress) as exc:
            await c.get("http://mixto.test/")
    assert exc.value.ip == "169.254.169.254"


@pytest.mark.parametrize("ip", ["::ffff:127.0.0.1", "64:ff9b::a9fe:a9fe", "2002:c0a8:0101::1"])
async def test_hostname_resolving_to_embedded_private_v4_blocked(ip: str) -> None:
    async with SafeClient(resolver=fake_resolver({"v6.test": [ip]})) as c:
        with pytest.raises(BlockedAddress):
            await c.get("http://v6.test/")


@pytest.mark.parametrize(
    "url", ["file:///etc/passwd", "ftp://example.com/", "gopher://example.com/", "dict://x:11211/"]
)
async def test_non_http_schemes_rejected(url: str) -> None:
    async with SafeClient(resolver=fake_resolver({})) as c:
        with pytest.raises(BlockedAddress):
            await c.get(url)


@pytest.mark.parametrize("url", ["http://", "no es una url", "http:///sin-host"])
async def test_malformed_urls_raise_value_error(url: str) -> None:
    async with SafeClient(resolver=fake_resolver({})) as c:
        with pytest.raises(ValueError):
            await c.get(url)


async def test_unresolvable_host_is_connect_error() -> None:
    async with SafeClient(resolver=fake_resolver({}), retries=0) as c:
        with pytest.raises(httpx.ConnectError):
            await c.get("http://no-existe.test/")


# ---------------------------------------------------------------- fijación de la IP


class RecordingBackend(httpcore.AsyncNetworkBackend):
    """Backend interno falso: anota a qué IP se conecta y con qué SNI; no abre sockets."""

    def __init__(self) -> None:
        self.connected: list[tuple[str, int]] = []
        self.sni: list[str | None] = []

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,  # noqa: ASYNC109 (firma de httpcore)
        local_address: str | None = None,
        socket_options: Iterable[Any] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        self.connected.append((host, port))
        return _TlsRecorder(self)

    async def connect_unix_socket(
        self,
        path: str,
        timeout: float | None = None,  # noqa: ASYNC109
        socket_options: Any = None,
    ) -> httpcore.AsyncNetworkStream:
        raise AssertionError("no se usan sockets unix")

    async def sleep(self, seconds: float) -> None:
        return None


class _TlsRecorder(httpcore.AsyncNetworkStream):
    def __init__(self, owner: RecordingBackend) -> None:
        self.owner = owner

    async def start_tls(
        self,
        ssl_context: ssl.SSLContext,
        server_hostname: str | None = None,
        timeout: float | None = None,  # noqa: ASYNC109 (firma de httpcore)
    ) -> httpcore.AsyncNetworkStream:
        self.owner.sni.append(server_hostname)
        raise httpcore.ConnectError("fin de la prueba")

    async def write(self, buffer: bytes, timeout: float | None = None) -> None:  # noqa: ASYNC109
        raise httpcore.WriteError("fin de la prueba")

    async def read(self, max_bytes: int, timeout: float | None = None) -> bytes:  # noqa: ASYNC109
        return b""

    async def aclose(self) -> None:
        return None


@pytest.fixture
def inner(monkeypatch: pytest.MonkeyPatch) -> RecordingBackend:
    backend = RecordingBackend()
    monkeypatch.setattr(http_mod, "_inner_backend", lambda: backend)
    return backend


async def test_rebinding_connects_only_to_checked_ip(inner: RecordingBackend) -> None:
    answers = iter([[PUBLIC], ["127.0.0.1"], ["127.0.0.1"]])
    calls: list[str] = []

    async def rebinding(host: str, port: int) -> list[str]:
        calls.append(host)
        return next(answers)

    async with SafeClient(resolver=rebinding, retries=0) as c:
        with pytest.raises(httpx.HTTPError):
            await c.get("https://rebind.test/path")
        assert inner.connected == [(PUBLIC, 443)]
        assert inner.sni == ["rebind.test"]  # TLS valida el nombre original, no la IP
        assert calls == ["rebind.test"]  # una sola resolución por conexión
        # La siguiente conexión vuelve a resolver y ya ve la IP privada: se bloquea.
        with pytest.raises(BlockedAddress):
            await c.get("https://rebind.test/path")
    assert all(host != "127.0.0.1" for host, _ in inner.connected)


async def test_tries_next_checked_ip_on_connect_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    tried: list[str] = []

    class Flaky(RecordingBackend):
        async def connect_tcp(self, host: str, port: int, **kw: Any) -> httpcore.AsyncNetworkStream:
            tried.append(host)
            if host == "8.8.4.4":
                raise httpcore.ConnectError("caída")
            return await super().connect_tcp(host, port, **kw)

    backend = Flaky()
    monkeypatch.setattr(http_mod, "_inner_backend", lambda: backend)
    resolver = fake_resolver({"dos.test": ["8.8.4.4", PUBLIC]})
    async with SafeClient(resolver=resolver, retries=0) as c:
        with pytest.raises(httpx.HTTPError):
            await c.get("https://dos.test/")
    assert tried == ["8.8.4.4", PUBLIC]


# ---------------------------------------------------------------- servidor local real


class LocalServer:
    """Servidor HTTP/1.1 mínimo en 127.0.0.1 que responde según la ruta pedida."""

    def __init__(self, routes: dict[str, bytes]) -> None:
        self.routes = routes
        self.requests: list[bytes] = []
        self.port = 0
        self._server: asyncio.Server | None = None

    async def __aenter__(self) -> "LocalServer":
        self._server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        self.port = self._server.sockets[0].getsockname()[1]
        return self

    async def __aexit__(self, *exc: object) -> None:
        assert self._server is not None
        self._server.close()
        await self._server.wait_closed()

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        head = await reader.readuntil(b"\r\n\r\n")
        self.requests.append(head)
        path = head.split(b" ")[1].decode().split("?")[0]
        writer.write(self.routes.get(path, b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\n\r\n"))
        await writer.drain()
        writer.close()


def ok(body: bytes) -> bytes:
    return b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\nConnection: close\r\n\r\n%s" % (
        len(body),
        body,
    )


def redirect(location: str) -> bytes:
    return (
        f"HTTP/1.1 302 Found\r\nLocation: {location}\r\nContent-Length: 0\r\n"
        "Connection: close\r\n\r\n"
    ).encode()


async def test_local_server_reachable_only_when_allowed() -> None:
    async with LocalServer({"/": ok(b"hola")}) as srv:
        url = f"http://127.0.0.1:{srv.port}/"
        async with SafeClient(resolver=fake_resolver({})) as c:
            with pytest.raises(BlockedAddress):
                await c.get(url)
        assert srv.requests == []
        async with SafeClient(resolver=fake_resolver({}), allow=["127.0.0.0/8"]) as c:
            r = await c.get(url)
    assert r.status_code == 200
    assert r.content == b"hola"


async def test_allowed_hostname_keeps_host_header() -> None:
    async with LocalServer({"/x": ok(b"ok")}) as srv:
        resolver = fake_resolver({"svc.test": ["127.0.0.1"]})
        async with SafeClient(resolver=resolver, allow=["127.0.0.0/8"]) as c:
            r = await c.get(f"http://svc.test:{srv.port}/x", params={"q": "1"})
    assert r.text == "ok"
    assert b"GET /x?q=1 HTTP/1.1" in srv.requests[0]
    assert f"host: svc.test:{srv.port}".encode() in srv.requests[0].lower()
    assert b"user-agent: rastro/0.1" in srv.requests[0].lower()


@pytest.mark.parametrize(
    ("target", "ip"),
    [("http://10.0.0.1/", "10.0.0.1"), ("http://metadata.test/latest", "169.254.169.254")],
)
async def test_redirect_to_blocked_destination_is_blocked(target: str, ip: str) -> None:
    async with LocalServer({"/r": redirect(target)}) as srv:
        resolver = fake_resolver({"metadata.test": ["169.254.169.254"]})
        async with SafeClient(resolver=resolver, allow=["127.0.0.0/8"]) as c:
            with pytest.raises(BlockedAddress) as exc:
                await c.get(f"http://127.0.0.1:{srv.port}/r")
    assert exc.value.ip == ip
    assert len(srv.requests) == 1


async def test_redirect_to_other_scheme_rejected() -> None:
    client = SafeClient(resolver=fake_resolver({}), allow=["127.0.0.0/8"])
    async with LocalServer({"/r": redirect("file:///etc/passwd")}) as srv, client as c:
        with pytest.raises((BlockedAddress, httpx.UnsupportedProtocol)):
            await c.get(f"http://127.0.0.1:{srv.port}/r")


async def test_max_redirects() -> None:
    async with LocalServer({}) as srv:
        srv.routes["/a"] = redirect(f"http://127.0.0.1:{srv.port}/a")
        async with SafeClient(
            resolver=fake_resolver({}), allow=["127.0.0.0/8"], max_redirects=3
        ) as c:
            with pytest.raises(httpx.TooManyRedirects):
                await c.get(f"http://127.0.0.1:{srv.port}/a")
    assert len(srv.requests) == 4


async def test_max_bytes_on_real_stream() -> None:
    routes = {"/big": ok(b"x" * 5000), "/fit": ok(b"y" * 1000)}
    client = SafeClient(resolver=fake_resolver({}), allow=["127.0.0.0/8"], max_bytes=1000)
    async with LocalServer(routes) as srv, client as c:
        with pytest.raises(ResponseTooLarge):
            await c.get(f"http://127.0.0.1:{srv.port}/big")
        r = await c.get(f"http://127.0.0.1:{srv.port}/fit")
    assert len(r.content) == 1000
