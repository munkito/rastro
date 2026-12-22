"""F6 seguridad (lote b): SafeClient. Redirecciones sin leer el cuerpo (F2), descompresión
acotada (F12) y deuda del rate limit (F50). Sin red ni BD: respx simula las respuestas."""

import asyncio
import gzip
import tracemalloc
import zlib
from collections.abc import AsyncIterator

import httpx
import pytest
import respx

from rastro_api.core.transforms import http as http_mod
from rastro_api.core.transforms.http import ResponseTooLarge, SafeClient
from rastro_api.core.transforms.http_rate import RateLimitBusy
from tests.test_transforms_http import LocalServer, fake_resolver


@pytest.fixture(autouse=True)
async def clean() -> AsyncIterator[None]:
    """Anula la fixture `clean` de conftest: estas pruebas no usan Postgres ni Redis."""
    yield


@pytest.fixture(autouse=True)
def fast_sleep(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    slept: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        slept.append(seconds)

    monkeypatch.setattr(http_mod, "_sleep", fake_sleep)
    return slept


class _Counting(httpx.AsyncByteStream):
    """Cuerpo infinito de 64 KiB por trozo; cuenta cuántos trozos se han leído."""

    def __init__(self) -> None:
        self.sent = 0

    async def __aiter__(self) -> AsyncIterator[bytes]:
        while self.sent < 4000:  # 250 MiB como mucho: el test falla si se lee todo
            self.sent += 1
            yield b"x" * 65536


async def test_f6sec_f2_redirect_hop_body_is_not_read() -> None:
    stream = _Counting()
    with respx.mock() as mock:
        mock.get("https://a.example.com/").mock(
            return_value=httpx.Response(
                302, headers={"Location": "https://b.example.com/"}, stream=stream
            )
        )
        mock.get("https://b.example.com/").mock(return_value=httpx.Response(200, content=b"ok"))
        async with SafeClient(max_bytes=1024 * 1024) as c:
            resp = await c.get("https://a.example.com/")
    assert resp.content == b"ok"
    assert stream.sent <= 2  # el cuerpo del salto no se lee (a lo sumo un trozo en vuelo)


async def test_f6sec_f2_redirect_limit_and_history_still_work() -> None:
    with respx.mock() as mock:
        mock.get("https://a.example.com/").mock(
            return_value=httpx.Response(302, headers={"Location": "https://a.example.com/"})
        )
        async with SafeClient(max_redirects=2, retries=0) as c:
            with pytest.raises(httpx.TooManyRedirects):
                await c.get("https://a.example.com/")


def _enc(body: bytes, encoding: str) -> bytes:
    """Respuesta HTTP cruda con el cuerpo ya comprimido (respx lo descomprimiría al crearla)."""
    head = f"HTTP/1.1 200 OK\r\nContent-Encoding: {encoding}\r\nContent-Length: {len(body)}\r\n"
    return head.encode() + b"Connection: close\r\n\r\n" + body


def _client(max_bytes: int = 1024 * 1024) -> SafeClient:
    return SafeClient(
        resolver=fake_resolver({}), allow=["127.0.0.0/8"], max_bytes=max_bytes, retries=0
    )


@pytest.mark.parametrize("kind", ["gzip", "deflate"])
async def test_f6sec_f12_compression_bomb_is_bounded(kind: str) -> None:
    raw = b"\x00" * (48 * 1024 * 1024)
    body = gzip.compress(raw, 9) if kind == "gzip" else zlib.compress(raw, 9)
    del raw
    assert len(body) < 100_000  # un solo trozo de red lo contiene entero
    async with LocalServer({"/": _enc(body, kind)}) as srv, _client() as c:
        tracemalloc.start()
        try:
            with pytest.raises(ResponseTooLarge):
                await c.get(f"http://127.0.0.1:{srv.port}/")
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
    assert peak < 8 * 1024 * 1024


async def test_f6sec_f12_gzip_still_decoded_and_stacked_bounded() -> None:
    stacked = gzip.compress(gzip.compress(b"\x00" * (32 * 1024 * 1024)))
    routes = {
        "/ok": _enc(gzip.compress(b"hola" * 1000), "gzip"),
        "/raw": _enc(zlib.compress(b"hola" * 1000)[2:-4], "deflate"),  # deflate crudo
        "/st": _enc(stacked, "gzip, gzip"),
    }
    async with LocalServer(routes) as srv, _client() as c:
        base = f"http://127.0.0.1:{srv.port}"
        assert (await c.get(f"{base}/ok")).content == b"hola" * 1000
        assert (await c.get(f"{base}/raw")).content == b"hola" * 1000
        # Auditoría 22/12 F1: las capas apiladas ya no se admiten (antes se cortaban por tamaño).
        with pytest.raises(httpx.DecodingError):
            await c.get(f"{base}/st")


async def test_f6sec_f12_unsupported_encoding_is_refused() -> None:
    async with (
        LocalServer({"/": _enc(b"zz", "br"), "/n": _enc(b"zz", "gzip, " * 3 + "gzip")}) as srv,
        _client() as c,
    ):
        for path in ("/", "/n"):
            with pytest.raises(httpx.DecodingError):
                await c.get(f"http://127.0.0.1:{srv.port}{path}")


async def test_f6sec_f50_debt_is_capped(
    monkeypatch: pytest.MonkeyPatch, fast_sleep: list[float]
) -> None:
    monkeypatch.setattr(http_mod, "_monotonic", lambda: 500.0)
    with respx.mock() as mock:
        mock.get("https://a.example.com/").mock(return_value=httpx.Response(200))
        async with SafeClient(rate_limit="1/h", rate_key="f6sec-f50-debt") as c:
            await c.get("https://a.example.com/")  # la ficha de la ráfaga
            for _ in range(20):  # el resto no acumula deuda: falla rápido
                with pytest.raises(RateLimitBusy):
                    await c.get("https://a.example.com/")
    assert fast_sleep == []


async def test_f6sec_f50_timed_out_reservation_is_refunded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(http_mod, "_monotonic", lambda: 600.0)

    async def hang(seconds: float) -> None:
        await asyncio.sleep(3600)

    monkeypatch.setattr(http_mod, "_sleep", hang)
    with respx.mock() as mock:
        mock.get("https://a.example.com/").mock(return_value=httpx.Response(200))
        c = SafeClient(rate_limit="1/m", rate_key="f6sec-f50-refund")
        await c.get("https://a.example.com/")  # gasta la ficha
        for _ in range(5):  # cada espera cancelada devuelve su reserva
            with pytest.raises(TimeoutError):
                await asyncio.wait_for(c.get("https://a.example.com/"), timeout=0.05)
        bucket = http_mod._BUCKETS["f6sec-f50-refund"]
        assert bucket.tokens > -1.5  # sin reembolso estaría en -5
        await c.aclose()
