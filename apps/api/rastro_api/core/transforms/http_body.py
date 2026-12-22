"""Lectura acotada del cuerpo de una respuesta, también si viene comprimido (F6 seg. F12).

httpx descomprime cada trozo de red de golpe y sin tope de salida: 64 KiB de gzip pueden
ser gigas. Aquí se leen los bytes **crudos** y se descomprimen a trozos de `CHUNK` como
mucho (`zlib.decompressobj().decompress(data, max_length)`), de modo que quien consume el
iterador puede cortar en cuanto pasa de su límite sin haber reservado memoria de más.

Solo se admiten `gzip` y `deflate` (el cliente solo los anuncia en `Accept-Encoding`), y una
sola codificación: `br`, `zstd`, una desconocida o varias apiladas dan `httpx.DecodingError`.

Auditoría 22/12 (F1, F7 y F4): se acota el **trabajo**, no solo la salida final. Los bytes
crudos y la salida de cada etapa gastan de un presupuesto de `WORK_FACTOR` veces el límite de
quien llama (más un margen fijo), así que ni una etapa intermedia que infla sin que nadie lo
vea ni un flujo de bloques deflate vacíos (entrada sin salida) leen sin fin. Los datos que
llegan tras el final del flujo comprimido son un error, no se saltan. Y el bucle cede al event
loop cada `YIELD_EVERY` trozos para que los plazos (`asyncio.timeout`) puedan saltar.

Decidido por Claude; revisable.
"""

import asyncio
import zlib
from collections.abc import AsyncIterator, Iterator

import httpx

__all__ = ["ACCEPT_ENCODING", "decoded_chunks"]

CHUNK = 64 * 1024  # salida máxima por llamada de descompresión
MAX_ENCODINGS = 1  # nadie apila codificaciones de forma legítima; más es un abuso
WORK_FACTOR = 4  # crudo + salida de cada etapa: como mucho 4 veces el límite...
WORK_SLACK = 4 * CHUNK  # ...más un margen por la granularidad de los trozos de red
YIELD_EVERY = 8  # trozos de salida entre cesiones al event loop
ACCEPT_ENCODING = "gzip, deflate"
_SUPPORTED = frozenset({"gzip", "deflate"})


class _Budget:
    """Trabajo que le queda a una respuesta: bytes crudos y salida de todas las etapas."""

    def __init__(self, limit: int) -> None:
        self._left = WORK_FACTOR * max(limit, 0) + WORK_SLACK

    def spend(self, n: int) -> None:
        self._left -= n
        if self._left < 0:
            raise httpx.DecodingError("el cuerpo exige demasiado trabajo de lectura")


class _Inflater:
    """Un nivel de descompresión zlib con salida acotada."""

    def __init__(self, kind: str, budget: _Budget) -> None:
        self._kind = kind
        self._budget = budget
        self._obj = zlib.decompressobj(16 + zlib.MAX_WBITS) if kind == "gzip" else None

    def _start(self, data: bytes) -> None:
        # `deflate` suele ser zlib (RFC 1950), pero algunos servidores mandan deflate crudo.
        wrapped = len(data) < 2 or (data[0] & 0x0F == 8 and ((data[0] << 8) | data[1]) % 31 == 0)
        self._obj = zlib.decompressobj(zlib.MAX_WBITS if wrapped else -zlib.MAX_WBITS)

    def _trailing(self) -> httpx.DecodingError:
        return httpx.DecodingError(f"datos tras el final del cuerpo {self._kind}")

    def feed(self, data: bytes) -> Iterator[bytes]:
        if not data:
            return
        if self._obj is None:
            self._start(data)
        obj = self._obj
        assert obj is not None
        if obj.eof:
            raise self._trailing()
        buf = data
        try:
            while True:
                out = obj.decompress(buf, CHUNK)
                if out:
                    self._budget.spend(len(out))
                    yield out
                if obj.eof:
                    if obj.unused_data or obj.unconsumed_tail:
                        raise self._trailing()
                    return
                buf = obj.unconsumed_tail
                if len(out) < CHUNK and not buf:
                    return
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


async def decoded_chunks(response: httpx.Response, *, limit: int) -> AsyncIterator[bytes]:
    """Cuerpo descomprimido en trozos de `CHUNK` como mucho (la respuesta va en `stream=True`).

    `limit` es lo más que quiere leer quien llama (`max_bytes` o `read_at_most`): de él sale el
    presupuesto de trabajo. Quien llama sigue contando la salida contra su propio tope.
    """
    budget = _Budget(limit)
    # Se descodifica en orden inverso al de `Content-Encoding` (el último aplicado, primero).
    stages = [_Inflater(e, budget) for e in reversed(_encodings(response))]
    pieces = 0
    async for raw in response.aiter_raw():
        budget.spend(len(raw))
        for piece in _chain(stages, raw):
            yield piece
            pieces += 1
            if pieces % YIELD_EVERY == 0:
                await asyncio.sleep(0)  # deja correr a los demás y a los plazos
