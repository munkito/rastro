"""Cliente HTTP común de los transforms (F2-11): SSRF, IP fijada, reintentos y rate limit.

Protección SSRF en dos capas:

1. Un *hook* de petición de httpx (se ejecuta en cada salto de una redirección) rechaza
   los esquemas que no son http/https y las IP literales prohibidas, con un error claro.
2. El transporte usa un `httpcore.AsyncConnectionPool` con un `network_backend` propio:
   cada conexión nueva resuelve el nombre **una vez**, comprueba **todas** las IP
   devueltas y conecta a una IP comprobada. No hay segunda resolución, así que un DNS
   que cambia de respuesta (rebinding) no puede colar una IP interna. TLS sigue usando
   el nombre original (SNI y verificación del certificado), porque httpcore lo toma de
   la petición, no del socket. Las redirecciones abren conexiones nuevas y pasan por
   el mismo backend.

F6b-1: `https_only` (también en cada redirección), `gate` (límites, cuota y concurrencia por
fuente, `source_limits.py`) y `download` (cuerpo a un fichero, con el tope contado al leer). Las
piezas anti-SSRF están en `http_ssrf.py`.

Los mensajes de error solo llevan el host y la IP: nunca cabeceras ni parámetros, que es
por donde viajan las API keys.
"""

import asyncio
import logging
import math
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager, nullcontext
from types import TracebackType
from typing import IO, TYPE_CHECKING, Any, Self

import httpcore
import httpx

from .http_body import ACCEPT_ENCODING, decoded_chunks
from .http_rate import RateLimitBusy, TokenBucket, parse_rate
from .http_ssrf import (
    BlockedAddress,
    IPAddress,
    IPNetwork,
    Resolver,
    _blocked,
    _default_resolver,
    _literal_ip,
    _parse_allow,
    _PinnedBackend,
    _PinnedTransport,
    is_blocked,
)

if TYPE_CHECKING:
    from .source_limits import SourceGate

# httpx registra cada petición en INFO con la URL completa, y la URL puede llevar la API key de
# la fuente (F2-02, «nunca se registran secretos»): sus loggers solo hablan a partir de WARNING.
for _name in ("httpx", "httpcore"):
    logging.getLogger(_name).setLevel(logging.WARNING)

__all__ = [
    "DEFAULT_MAX_BYTES",
    "BlockedAddress",
    "IPAddress",
    "IPNetwork",
    "RateLimitBusy",
    "Resolver",
    "ResponseTooLarge",
    "SafeClient",
    "is_blocked",
    "parse_rate",
]


DEFAULT_USER_AGENT = "Rastro/0.1 (+https://github.com/munkito/rastro)"
DEFAULT_MAX_BYTES = 20 * 1024 * 1024
RETRY_STATUSES = frozenset({429, 502, 503, 504})
BACKOFF_BASE = 0.5
BACKOFF_CAP = 8.0
RETRY_AFTER_CAP = 60.0


# Puntos de inyección para las pruebas (se leen en cada uso, así se pueden sustituir).
_sleep: Callable[[float], Awaitable[None]] = asyncio.sleep
_monotonic: Callable[[], float] = time.monotonic


def _inner_backend() -> httpcore.AsyncNetworkBackend:
    """Backend real que abre los sockets (siempre hacia una IP ya comprobada)."""
    return httpcore.AnyIOBackend()


class ResponseTooLarge(Exception):
    """El cuerpo de la respuesta supera `max_bytes`; se corta la descarga."""

    def __init__(self, host: str, limit: int) -> None:
        self.host = host
        self.limit = limit
        super().__init__(f"respuesta de {host} mayor que {limit} bytes")


_BUCKETS: dict[str, TokenBucket] = {}


def _bucket_for(spec: str, key: str | None) -> TokenBucket:
    count, period = parse_rate(spec)
    if key is None:
        return TokenBucket(count, period, float(count), _monotonic())
    bucket = _BUCKETS.get(key)
    if bucket is None:
        bucket = _BUCKETS[key] = TokenBucket(count, period, float(count), _monotonic())
    else:  # la misma clave con otra cadencia: manda la última configuración
        bucket.capacity, bucket.period = count, period
    return bucket


# ---------------------------------------------------------------- cliente


def _retry_after(response: httpx.Response) -> float | None:
    value = response.headers.get("Retry-After", "").strip()
    try:
        seconds = float(value)
    except ValueError:
        return None
    if not math.isfinite(seconds):
        return None
    return min(max(seconds, 0.0), RETRY_AFTER_CAP)


def _backoff(attempt: int) -> float:
    return float(min(BACKOFF_BASE * 2**attempt, BACKOFF_CAP))


_RETRYABLE_ERRORS = (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError)


def _parse_stub(url: str) -> httpx.URL:
    """URL base de las fuentes simuladas (solo E2E): http(s) con host, sin ruta ni consulta."""
    try:
        parsed = httpx.URL(url)
    except (httpx.InvalidURL, TypeError) as exc:
        raise ValueError("RASTRO_SOURCE_STUB mal formada") from exc
    if parsed.scheme not in ("http", "https") or not parsed.host:
        raise ValueError("RASTRO_SOURCE_STUB debe ser http(s)://host[:puerto]")
    return parsed


def _to_stub(stub: httpx.URL, url: httpx.URL) -> httpx.URL:
    """`https://host:puerto/ruta?c` → `<stub>/host:puerto/ruta?c` (con SSRF)."""
    netloc = url.netloc.decode("ascii")
    return stub.copy_with(raw_path=f"/{netloc}{url.raw_path.decode('ascii')}".encode("ascii"))


class SafeClient:
    """Cliente HTTP saliente de los transforms. Úsalo con `async with`."""

    supports_read_cap = True  # `get(..., read_at_most=)`: los transforms lo consultan

    def __init__(
        self,
        *,
        timeout: float = 30.0,
        retries: int = 2,
        rate_limit: str | None = None,
        rate_key: str | None = None,
        allow: Sequence[str] = (),
        resolver: Resolver | None = None,
        user_agent: str | None = DEFAULT_USER_AGENT,
        max_redirects: int = 5,
        max_bytes: int = DEFAULT_MAX_BYTES,
        source_stub: str | None = None,
        https_only: bool = False,
        gate: "SourceGate | None" = None,
    ) -> None:
        if retries < 0 or max_redirects < 0 or max_bytes < 1:
            raise ValueError("retries, max_redirects y max_bytes deben ser positivos")
        self._allow = _parse_allow(allow)
        self._stub = _parse_stub(source_stub) if source_stub else None
        self._bucket = _bucket_for(rate_limit, rate_key) if rate_limit else None
        self._retries = retries
        self._max_bytes = max_bytes
        self._max_redirects = max_redirects
        self._https_only = https_only
        self._gate = gate
        backend = _PinnedBackend(resolver or _default_resolver, self._allow, _inner_backend())
        self._client = httpx.AsyncClient(
            transport=_PinnedTransport(backend),
            timeout=httpx.Timeout(timeout),
            follow_redirects=False,  # las redirecciones las sigue `_send` (F6 seg. F2)
            trust_env=False,
            headers={
                "User-Agent": user_agent or DEFAULT_USER_AGENT,
                "Accept-Encoding": ACCEPT_ENCODING,
            },
            event_hooks={"request": [self._check_request]},
        )

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._client.aclose()

    async def get(
        self,
        url: str,
        *,
        params: Mapping[str, str] | None = None,
        headers: Mapping[str, str] | None = None,
        follow_redirects: bool = True,
        read_at_most: int | None = None,
    ) -> httpx.Response:
        """`follow_redirects=False` devuelve la 3xx; `read_at_most` deja de leer pasado ese
        tamaño sin error (el cuerpo trae un byte más para que se note el recorte)."""
        return await self._request(
            "GET",
            url,
            params=params,
            headers=headers,
            follow=follow_redirects,
            read_at_most=read_at_most,
        )

    async def head(
        self, url: str, *, headers: Mapping[str, str] | None = None, follow_redirects: bool = True
    ) -> httpx.Response:
        """`HEAD` con las mismas reglas que `get` (conjuntos con clave, F6b-3: GeoLite2 no
        cuenta los `HEAD` en su límite diario). Sin seguir, devuelve la 3xx."""
        return await self._request("HEAD", url, headers=headers, follow=follow_redirects)

    async def post(
        self,
        url: str,
        *,
        json: Any = None,
        data: Mapping[str, str] | None = None,
        headers: Mapping[str, str] | None = None,
        content: bytes | None = None,
    ) -> httpx.Response:
        return await self._request(
            "POST", url, json=json, data=data, headers=headers, content=content
        )

    async def download(
        self, url: str, sink: IO[bytes], *, headers: Mapping[str, str] | None = None
    ) -> httpx.Response:
        """GET que escribe el cuerpo (ya descomprimido) en `sink` a trozos, con el tope de
        `max_bytes` contado al leer: nunca está entero en memoria. La respuesta vuelve sin cuerpo
        (`content == b""`); un 304 o un error HTTP no escriben nada útil y quien llama mira el
        estado. Un reintento vacía `sink` antes de volver a escribir."""
        return await self._request("GET", url, headers=headers, sink=sink)

    # -------------------------------------------------------------- interno

    def _is_stub(self, url: httpx.URL) -> bool:
        return self._stub is not None and (url.host, url.port) == (self._stub.host, self._stub.port)

    async def _check_request(self, request: httpx.Request) -> None:
        """Hook de cada salto (también tras redirección): esquema e IP literal."""
        host = request.url.host
        if request.url.scheme not in ("http", "https"):
            raise BlockedAddress(host or request.url.scheme, None, "esquema no permitido")
        if self._https_only and request.url.scheme != "https" and not self._is_stub(request.url):
            raise BlockedAddress(host, None, "solo https")
        literal = _literal_ip(host)
        if literal is not None and _blocked(literal, self._allow):
            raise BlockedAddress(host, str(literal))

    def _validate_url(self, url: str) -> httpx.URL:
        """URL mal formada o sin host → ValueError; esquema no http(s) → BlockedAddress."""
        try:
            parsed = httpx.URL(url)
        except (httpx.InvalidURL, TypeError) as exc:
            raise ValueError("URL mal formada") from exc
        if parsed.scheme and parsed.scheme not in ("http", "https"):
            raise BlockedAddress(parsed.host or parsed.scheme, None, "esquema no permitido")
        if parsed.scheme not in ("http", "https") or not parsed.host:
            raise ValueError("URL mal formada: falta el esquema http(s) o el host")
        if self._https_only and parsed.scheme != "https":
            raise BlockedAddress(parsed.host, None, "solo https")
        return parsed

    async def _wait_turn(self) -> None:
        """Ficha del cubo propio y, con `gate`, de los cubos y la cuota diaria de la fuente."""
        for bucket in (self._bucket, self._gate):
            if bucket is None:
                continue
            wait = bucket.reserve(_monotonic())
            if wait > 0:
                try:
                    await _sleep(wait)
                except BaseException:  # cancelada o vencida: la ficha no se usó (F6 seg. F50)
                    bucket.refund()
                    raise
        if self._gate is not None:
            await self._gate.consume()

    async def _request(
        self,
        method: str,
        url: str,
        *,
        params: Mapping[str, str] | None = None,
        headers: Mapping[str, str] | None = None,
        json: Any = None,
        data: Mapping[str, str] | None = None,
        content: bytes | None = None,
        follow: bool = True,
        read_at_most: int | None = None,
        sink: IO[bytes] | None = None,
    ) -> httpx.Response:
        parsed = self._validate_url(url)
        if self._stub is not None:
            parsed = _to_stub(self._stub, parsed)
        retries = self._retries if self._gate is None else self._gate.retries(self._retries)
        attempt = 0
        while True:
            await self._wait_turn()
            request = self._client.build_request(
                method,
                parsed,
                params=params,
                headers=headers,
                json=json,
                data=data,
                content=content,
            )
            if sink is not None:
                sink.seek(0)
                sink.truncate()
            slot: AbstractAsyncContextManager[Any] = (
                self._gate.slot() if self._gate is not None else nullcontext()
            )
            try:
                async with slot:
                    response = await self._send(request, follow, read_at_most, sink)
            except _RETRYABLE_ERRORS:
                if attempt >= retries:
                    raise
                await _sleep(_backoff(attempt))
                attempt += 1
                continue
            if self._gate is not None:
                self._gate.check(response)  # 429 o 402: `QuotaExhausted`, sin reintentar
            if response.status_code not in RETRY_STATUSES or attempt >= retries:
                return response
            delay = _retry_after(response)
            await _sleep(_backoff(attempt) if delay is None else delay)
            attempt += 1

    async def _open(self, request: httpx.Request, follow: bool) -> httpx.Response:
        """Envía y sigue las redirecciones si `follow`; la respuesta queda en streaming.

        Las redirecciones se siguen aquí y no en httpx: httpx lee entero el cuerpo de cada
        salto 3xx sin tope (F6 seg. F2). Un salto se cierra sin leer su cuerpo.
        """
        history: list[httpx.Response] = []
        while True:
            response = await self._client.send(request, stream=True, follow_redirects=False)
            response.history = list(history)
            nxt = response.next_request
            if not follow or nxt is None:
                return response
            await response.aclose()
            response._content = b""  # el cuerpo del salto no se leyó ni se necesita
            history.append(response)
            if len(history) > self._max_redirects:
                raise httpx.TooManyRedirects("Exceeded maximum allowed redirects.", request=request)
            request = nxt

    async def _send(
        self,
        request: httpx.Request,
        follow: bool = True,
        read_at_most: int | None = None,
        sink: IO[bytes] | None = None,
    ) -> httpx.Response:
        """Envía y lee el cuerpo con el tope de `max_bytes` (a memoria o a `sink`)."""
        response = await self._open(request, follow)
        try:
            declared = response.headers.get("Content-Length", "")
            if read_at_most is None and declared.isdigit() and int(declared) > self._max_bytes:
                raise ResponseTooLarge(response.url.host, self._max_bytes)
            chunks: list[bytes] = []
            size = 0
            # Se cuentan los bytes ya descomprimidos y de trozo en trozo: frena las bombas. El
            # trabajo total (crudo y etapas) lo acota `decoded_chunks` con el límite efectivo.
            limit = self._max_bytes if read_at_most is None else min(read_at_most, self._max_bytes)
            async for chunk in decoded_chunks(response, limit=limit):
                size += len(chunk)
                if size > self._max_bytes:
                    raise ResponseTooLarge(response.url.host, self._max_bytes)
                if sink is not None:
                    sink.write(chunk)
                    continue
                chunks.append(chunk)
                if read_at_most is not None and size > read_at_most:
                    break  # recorte pedido: se deja de leer y se cierra la conexión
            # Igual que `Response.aread()`, pero con el tope ya aplicado.
            body = b"".join(chunks)
            if read_at_most is not None:
                body = body[: read_at_most + 1]
            response._content = body
        finally:
            await response.aclose()
        return response
