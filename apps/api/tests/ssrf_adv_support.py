"""Soporte de las pruebas adversariales SSRF: canarios locales, resolver falso y helpers."""

import asyncio
from collections.abc import AsyncIterator, Callable
from typing import Any

import httpx
import pytest

from rastro_api.core.transforms.http import BlockedAddress, SafeClient

SECRET = "SUPERSECRET-ADV-1"
LOCAL = ["127.0.0.0/8"]
TESTNET = "198.51.100.7"  # TEST-NET-2: no enruta; sirve de IP "publica" sin red real
TESTNET_ALLOW = ["198.51.100.0/24"]


def reply(status: int = 200, headers: dict[str, str] | None = None, body: bytes = b"ok") -> bytes:
    h = {"Content-Length": str(len(body)), "Connection": "close", **(headers or {})}
    head = f"HTTP/1.1 {status} X\r\n" + "".join(f"{k}: {v}\r\n" for k, v in h.items())
    return head.encode() + b"\r\n" + body


def redirect(location: str, status: int = 302) -> Callable[[str, dict[str, str]], bytes]:
    return lambda _p, _h: reply(status, {"Location": location}, b"")


class Canary:
    """Servidor HTTP minimo que registra cada peticion recibida."""

    def __init__(
        self,
        host: str = "127.0.0.1",
        respond: Callable[[str, dict[str, str]], bytes] | None = None,
        stream_forever: bool = False,
    ) -> None:
        self.host = host
        self.respond = respond or (lambda _p, _h: reply())
        self.stream_forever = stream_forever
        self.hits: list[dict[str, Any]] = []
        self.sent = 0
        self.port = 0
        self._server: asyncio.base_events.Server | None = None

    async def start(self) -> "Canary":
        self._server = await asyncio.start_server(self._handle, self.host, 0)
        self.port = self._server.sockets[0].getsockname()[1]
        return self

    async def stop(self) -> None:
        if self._server:
            self._server.close()

    def url(self, path: str = "/") -> str:
        return f"http://{self.host}:{self.port}{path}"

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            raw = await reader.readuntil(b"\r\n\r\n")
            lines = raw.decode("latin-1").split("\r\n")
            headers = {}
            for ln in lines[1:]:
                if ": " in ln:
                    k, v = ln.split(": ", 1)
                    headers[k.lower()] = v
            path = lines[0].split(" ")[1]
            self.hits.append({"line": lines[0], "path": path, "headers": headers})
            if self.stream_forever:
                writer.write(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n")
                chunk = b"%x\r\n" % 16384 + b"A" * 16384 + b"\r\n"
                while self.sent < 50_000_000:  # tope de seguridad del propio canario
                    writer.write(chunk)
                    await writer.drain()
                    self.sent += len(chunk)
            else:
                writer.write(self.respond(path, headers))
                await writer.drain()
        except (ConnectionError, asyncio.IncompleteReadError, OSError):
            pass
        finally:
            writer.close()


class FakeResolver:
    """Resolver falso: mapa host -> IPs; cuenta llamadas; hosts desconocidos fallan."""

    def __init__(
        self, mapping: dict[str, list[str]] | None = None, seq: list[list[str]] | None = None
    ):
        self.mapping = mapping or {}
        self.seq = seq
        self.calls: list[str] = []

    async def __call__(self, host: str, port: int) -> list[str]:
        self.calls.append(host)
        if self.seq is not None:
            return list(self.seq[min(len(self.calls) - 1, len(self.seq) - 1)])
        key = host.lower().rstrip(".")
        if key in self.mapping:
            return list(self.mapping[key])
        raise OSError(f"sin resolucion para {host}")


async def attempt(url: str, **kw: Any) -> tuple[httpx.Response | None, BaseException | None]:
    kw.setdefault("timeout", 3.0)
    kw.setdefault("retries", 0)
    async with SafeClient(**kw) as client:
        try:
            return await asyncio.wait_for(client.get(url), 20), None
        except Exception as exc:
            return None, exc


def refused(exc: BaseException | None, *extra: type[BaseException]) -> bool:
    return isinstance(exc, (BlockedAddress, httpx.InvalidURL, ValueError, *extra))


def words(text: str) -> list[str]:
    """Lista compacta de cadenas sin espacios para parametrizar."""
    return text.split()


@pytest.fixture
async def a() -> AsyncIterator[Canary]:
    c = await Canary("127.0.0.1").start()
    yield c
    await c.stop()


@pytest.fixture
async def b() -> AsyncIterator[Canary]:
    c = await Canary("127.0.0.2").start()
    yield c
    await c.stop()
