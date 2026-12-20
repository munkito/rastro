"""Lectura acotada del cuerpo de una respuesta, también si viene comprimido (F6 seg. F12).

httpx descomprime cada trozo de red de golpe y sin tope de salida: 64 KiB de gzip pueden
ser gigas. Aquí se leen los bytes **crudos** y se descomprimen a trozos de `CHUNK` como
mucho (`zlib.decompressobj().decompress(data, max_length)`), de modo que quien consume el
iterador puede cortar en cuanto pasa de su límite sin haber reservado memoria de más.

Solo se admiten `gzip` y `deflate` (el cliente solo los anuncia en `Accept-Encoding`). Una
codificación que no se pueda acotar (`br`, `zstd`, desconocida) o más de `MAX_ENCODINGS`
apiladas se rechazan con `httpx.DecodingError`.

Decidido por Claude; revisable.
"""

import zlib
from collections.abc import AsyncIterator, Iterator

import httpx

__all__ = ["ACCEPT_ENCODING", "decoded_chunks"]

CHUNK = 64 * 1024  # salida máxima por llamada de descompresión
MAX_ENCODINGS = 3  # `Content-Encoding: gzip, gzip, gzip`; más es un abuso
ACCEPT_ENCODING = "gzip, deflate"
_SUPPORTED = frozenset({"gzip", "deflate"})


class _Inflater:
    """Un nivel de descompresión zlib con salida acotada."""

    def __init__(self, kind: str) -> None:
        self._kind = kind
        self._obj = zlib.decompressobj(16 + zlib.MAX_WBITS) if kind == "gzip" else None

    def _start(self, data: bytes) -> None:
        # `deflate` suele ser zlib (RFC 1950), pero algunos servidores mandan deflate crudo.
        wrapped = len(data) < 2 or (data[0] & 0x0F == 8 and ((data[0] << 8) | data[1]) % 31 == 0)
        self._obj = zlib.decompressobj(zlib.MAX_WBITS if wrapped else -zlib.MAX_WBITS)

    def feed(self, data: bytes) -> Iterator[bytes]:
        if self._obj is None:
            self._start(data)
        obj = self._obj
        assert obj is not None
        buf = data
        try:
            while not obj.eof:  # lo que sigue al final del flujo se ignora
                out = obj.decompress(buf, CHUNK)
                if out:
                    yield out
                buf = obj.unconsumed_tail
                if len(out) < CHUNK and not buf:
                    break
        except zlib.error as exc:
            raise httpx.DecodingError(f"cuerpo {self._kind} corrupto") from exc


def _chain(stages: list[_Inflater], data: bytes) -> Iterator[bytes]:
    """Pasa `data` por todas las etapas, de forma perezosa (un trozo cada vez)."""
    if not stages:
        yield data
        return
    for piece in stages[0].feed(data):
        yield from _chain(stages[1:], piece)


def _encodings(response: httpx.Response) -> list[str]:
    values = response.headers.get_list("content-encoding", split_commas=True)
    found = [v.strip().lower() for v in values if v.strip().lower() not in ("", "identity")]
    if len(found) > MAX_ENCODINGS or any(e not in _SUPPORTED for e in found):
        raise httpx.DecodingError("codificación de contenido no admitida")
    return found


async def decoded_chunks(response: httpx.Response) -> AsyncIterator[bytes]:
    """Cuerpo descomprimido en trozos de `CHUNK` como mucho (la respuesta va en `stream=True`)."""
    # Se descodifica en orden inverso al de `Content-Encoding` (el último aplicado, primero).
    stages = [_Inflater(e) for e in reversed(_encodings(response))]
    async for raw in response.aiter_raw():
        for piece in _chain(stages, raw):
            yield piece
