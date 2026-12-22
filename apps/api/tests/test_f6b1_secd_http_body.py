"""Auditoría 22/12 F1 (+F7) y F4: el trabajo de descompresión está acotado, no solo la salida.

- Se cuentan los bytes crudos y la salida de **cada** etapa contra un presupuesto que sale del
  límite de quien llama (F1/F7: las etapas intermedias ya no inflan gigas sin contar).
- Datos tras el final del flujo comprimido: `DecodingError` (F4: antes se saltaban sin contar).
- Bloques deflate vacíos (entrada sin salida): los acota el presupuesto de bytes crudos (F4).
- Solo una codificación (`MAX_ENCODINGS = 1`) y el bucle cede al event loop (F1).
Sin red ni BD: el cuerpo es un `AsyncByteStream` de prueba o respx.
"""

import asyncio
import gzip
import zlib
from collections.abc import AsyncIterator, Iterable

import httpx
import pytest
import respx

from rastro_api.core.transforms import http_body
from rastro_api.core.transforms.http import SafeClient
from rastro_api.core.transforms.http_body import decoded_chunks

EMPTY_BLOCK = b"\x00\x00\x00\xff\xff"  # bloque stored no final de longitud 0: válido, sin salida
GZIP_HEADER = b"\x1f\x8b\x08\x00\x00\x00\x00\x00\x00\xff"


@pytest.fixture(autouse=True)
async def clean() -> AsyncIterator[None]:
    """Anula la fixture `clean` de conftest: estas pruebas no usan Postgres ni Redis."""
    yield


class _Stream(httpx.AsyncByteStream):
    """Cuerpo a trozos; `endless` repite el último trozo hasta `cap` veces. Cuenta lo enviado."""

    def __init__(self, chunks: Iterable[bytes], endless: bytes = b"", cap: int = 20_000) -> None:
        self.chunks = list(chunks)
        self.endless = endless
        self.cap = cap
        self.sent = 0

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for chunk in self.chunks:
            self.sent += 1
            yield chunk
        while self.endless and self.sent < self.cap:
            self.sent += 1
            yield self.endless


def _response(stream: _Stream, encoding: str) -> httpx.Response:
    return httpx.Response(200, headers={"Content-Encoding": encoding}, stream=stream)


async def _drain(response: httpx.Response, limit: int) -> bytes:
    """Consume `decoded_chunks` sin contar (como un llamante descuidado): el tope es el suyo."""
    out = bytearray()
    async for piece in decoded_chunks(response, limit=limit):
        out += piece
    return bytes(out)


# --- comportamiento normal ----------------------------------------------------------------


@pytest.mark.parametrize("encoding", ["gzip", "deflate", "identity", ""])
async def test_single_encoding_still_decoded(encoding: str) -> None:
    raw = b"hola mundo " * 5000
    body = {"gzip": gzip.compress, "deflate": zlib.compress}.get(encoding, bytes)(raw)
    chunks = [body[i : i + 1000] for i in range(0, len(body), 1000)]
    assert await _drain(_response(_Stream(chunks), encoding), limit=len(raw)) == raw


# --- F1/F7: codificaciones apiladas y trabajo de las etapas intermedias --------------------


async def test_stacked_encodings_are_refused() -> None:
    body = gzip.compress(gzip.compress(b"hola"))
    with pytest.raises(httpx.DecodingError):
        await _drain(_response(_Stream([body]), "gzip, gzip"), limit=1024)


async def test_every_stage_output_counts_against_the_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Aunque se volvieran a admitir capas, la salida intermedia cuenta: el llamante no la ve."""
    monkeypatch.setattr(http_body, "MAX_ENCODINGS", 3)
    # La capa intermedia infla a 64 MiB; la interna es una bomba de ceros que el llamante no cuenta.
    body = gzip.compress(gzip.compress(b"\x00" * (64 * 1024 * 1024), 9), 9)
    with pytest.raises(httpx.DecodingError):
        await _drain(_response(_Stream([body]), "gzip, gzip"), limit=64 * 1024)


async def test_raw_bytes_count_even_without_encoding() -> None:
    stream = _Stream([], endless=b"x" * 16384)
    with pytest.raises(httpx.DecodingError):
        await _drain(_response(stream, "identity"), limit=8 * 1024)
    assert stream.sent < 64


# --- F4: datos tras el final del flujo y bloques vacíos ------------------------------------


@pytest.mark.parametrize("encoding", ["gzip", "deflate"])
async def test_data_after_end_of_stream_in_same_chunk_fails(encoding: str) -> None:
    member = gzip.compress(b"x") if encoding == "gzip" else zlib.compress(b"x")
    with pytest.raises(httpx.DecodingError):
        await _drain(_response(_Stream([member + b"basura"]), encoding), limit=1024 * 1024)


@pytest.mark.parametrize("encoding", ["gzip", "deflate"])
async def test_data_after_end_of_stream_in_later_chunk_fails(encoding: str) -> None:
    member = gzip.compress(b"x") if encoding == "gzip" else zlib.compress(b"x")
    stream = _Stream([member], endless=b"\xaa" * 65536)
    with pytest.raises(httpx.DecodingError):
        await _drain(_response(stream, encoding), limit=1024 * 1024)
    assert stream.sent <= 2


@pytest.mark.parametrize(
    ("encoding", "head"), [("deflate", b""), ("gzip", GZIP_HEADER)], ids=["deflate", "gzip"]
)
async def test_empty_deflate_blocks_are_bounded_by_raw_budget(encoding: str, head: bytes) -> None:
    stream = _Stream([head + EMPTY_BLOCK * 100], endless=EMPTY_BLOCK * 2000)  # 10 KB por trozo
    with pytest.raises(httpx.DecodingError):
        await _drain(_response(stream, encoding), limit=16 * 1024)
    assert stream.sent < 50


async def test_safeclient_read_at_most_bounds_the_raw_read() -> None:
    """F4 por SafeClient: `read_at_most` pequeño acota la lectura aunque no salga nada."""
    stream = _Stream([GZIP_HEADER], endless=EMPTY_BLOCK * 2000)
    with respx.mock() as mock:
        mock.get("https://a.example.com/").mock(
            return_value=httpx.Response(200, headers={"Content-Encoding": "gzip"}, stream=stream)
        )
        async with SafeClient(max_bytes=10 * 1024 * 1024, retries=0) as c:
            with pytest.raises(httpx.DecodingError):
                await c.get("https://a.example.com/", read_at_most=1024)
    assert stream.sent < 50


# --- F1: el bucle cede al event loop -------------------------------------------------------


async def test_decoding_yields_to_the_event_loop() -> None:
    body = gzip.compress(b"\x00" * (4 * 1024 * 1024), 9)  # un solo trozo crudo, 64 trozos de salida
    ticks = 0
    done = False

    async def ticker() -> None:
        nonlocal ticks
        while not done:
            ticks += 1
            await asyncio.sleep(0)

    task = asyncio.create_task(ticker())
    await asyncio.sleep(0)
    start = ticks
    out = await _drain(_response(_Stream([body]), "gzip"), limit=4 * 1024 * 1024)
    during = ticks - start
    done = True
    await task
    assert len(out) == 4 * 1024 * 1024
    assert during >= 4
