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

Los mensajes de error solo llevan el host y la IP: nunca cabeceras ni parámetros, que es
por donde viajan las API keys.
"""

import asyncio
import ipaddress
import logging
import socket
import time
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from types import TracebackType
from typing import Any, Self

import httpcore
import httpx

from .http_body import ACCEPT_ENCODING, decoded_chunks
from .http_rate import RateLimitBusy, TokenBucket, parse_rate

# httpx registra cada petición en INFO con la URL completa, y la URL puede llevar la API key de
# la fuente (F2-02, «nunca se registran secretos»): sus loggers solo hablan a partir de WARNING.
for _name in ("httpx", "httpcore"):
    logging.getLogger(_name).setLevel(logging.WARNING)

__all__ = [
    "DEFAULT_MAX_BYTES",
    "BlockedAddress",
    "RateLimitBusy",
    "ResponseTooLarge",
    "SafeClient",
    "is_blocked",
    "parse_rate",
]

Resolver = Callable[[str, int], Awaitable[list[str]]]
IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address
IPNetwork = ipaddress.IPv4Network | ipaddress.IPv6Network

DEFAULT_USER_AGENT = "Rastro/0.1 (+https://github.com/munkito/Rastro)"
DEFAULT_MAX_BYTES = 20 * 1024 * 1024
RETRY_STATUSES = frozenset({429, 502, 503, 504})
BACKOFF_BASE = 0.5
BACKOFF_CAP = 8.0
RETRY_AFTER_CAP = 60.0

# Rangos prohibidos además de todo lo que `ipaddress` no considera global.
_BLOCKED: tuple[IPNetwork, ...] = tuple(
    ipaddress.ip_network(n)
    for n in (
        "0.0.0.0/8",
        "10.0.0.0/8",
        "100.64.0.0/10",
        "127.0.0.0/8",
        "169.254.0.0/16",
        "172.16.0.0/12",
        "192.0.0.0/24",
        "192.168.0.0/16",
        "198.18.0.0/15",
        "224.0.0.0/4",
        "240.0.0.0/4",
        "255.255.255.255/32",
        "::/128",
        "::1/128",
        "fc00::/7",
        "fe80::/10",
        "ff00::/8",
    )
)
_NAT64 = ipaddress.IPv6Network("64:ff9b::/96")

# Puntos de inyección para las pruebas (se leen en cada uso, así se pueden sustituir).
_sleep: Callable[[float], Awaitable[None]] = asyncio.sleep
_monotonic: Callable[[], float] = time.monotonic


def _inner_backend() -> httpcore.AsyncNetworkBackend:
    """Backend real que abre los sockets (siempre hacia una IP ya comprobada)."""
    return httpcore.AnyIOBackend()


class BlockedAddress(Exception):
    """Destino prohibido: esquema no http(s) o IP interna, reservada o no global."""

    def __init__(self, host: str, ip: str | None = None, reason: str = "destino prohibido") -> None:
        self.host = host
        self.ip = ip
        where = f"{host} ({ip})" if ip and ip != host else host
        super().__init__(f"{reason}: {where}")


class ResponseTooLarge(Exception):
    """El cuerpo de la respuesta supera `max_bytes`; se corta la descarga."""

    def __init__(self, host: str, limit: int) -> None:
        self.host = host
        self.limit = limit
        super().__init__(f"respuesta de {host} mayor que {limit} bytes")


# ---------------------------------------------------------------- funciones puras


def _embedded_v4(addr: IPAddress) -> ipaddress.IPv4Address | None:
    """IPv4 incrustada en una IPv6 (IPv4-mapped, NAT64 64:ff9b::/96 o 6to4 2002::/16)."""
    if not isinstance(addr, ipaddress.IPv6Address):
        return None
    if addr.ipv4_mapped is not None:
        return addr.ipv4_mapped
    if addr in _NAT64:
        return ipaddress.IPv4Address(int(addr) & 0xFFFFFFFF)
    return addr.sixtofour


def _parse_allow(allow: Iterable[str]) -> tuple[IPNetwork, ...]:
    """Valida los CIDR permitidos por el admin (ValueError si alguno no lo es)."""
    return tuple(ipaddress.ip_network(cidr.strip(), strict=False) for cidr in allow)


def _blocked(addr: IPAddress, allow: Sequence[IPNetwork]) -> bool:
    embedded = _embedded_v4(addr)
    candidates: list[IPAddress] = [addr] if embedded is None else [addr, embedded]
    if any(c.version == n.version and c in n for c in candidates for n in allow):
        return False
    # Con una IPv4 incrustada decide la IPv4: es a ella a la que se acaba llegando.
    target = embedded if embedded is not None else addr
    return not target.is_global or any(
        target.version == n.version and target in n for n in _BLOCKED
    )


def is_blocked(ip: str, allow: Sequence[str] = ()) -> bool:
    """True si la IP está prohibida. Lo que no es una IP válida (o lleva zona) se bloquea."""
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return True
    return _blocked(addr, _parse_allow(allow))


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


# ---------------------------------------------------------------- transporte con IP fijada


async def _default_resolver(host: str, port: int) -> list[str]:
    """getaddrinfo en un hilo (lo hace el bucle de asyncio)."""
    infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return [str(info[4][0]) for info in infos]


def _literal_ip(host: str) -> IPAddress | None:
    try:
        return ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        return None


class _PinnedBackend(httpcore.AsyncNetworkBackend):
    """Resuelve una vez, comprueba todas las IP y conecta solo a una IP comprobada."""

    def __init__(
        self, resolver: Resolver, allow: Sequence[IPNetwork], inner: httpcore.AsyncNetworkBackend
    ) -> None:
        self._resolver = resolver
        self._allow = allow
        self._inner = inner

    async def _checked_ips(self, host: str, port: int) -> list[str]:
        literal = _literal_ip(host)
        if literal is not None:
            raw = [str(literal)]
        else:
            try:
                raw = await self._resolver(host, port)
            except (OSError, UnicodeError) as exc:
                raise httpcore.ConnectError(f"no se pudo resolver {host}") from exc
        ips: list[str] = []
        for ip in raw:
            try:
                addr = ipaddress.ip_address(ip)
            except ValueError:  # incluye IPv6 con zona (fe80::1%eth0)
                raise BlockedAddress(host, ip) from None
            if _blocked(addr, self._allow):
                raise BlockedAddress(host, str(addr))
            if str(addr) not in ips:
                ips.append(str(addr))
        if not ips:
            raise httpcore.ConnectError(f"{host} no tiene direcciones")
        return ips

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,  # noqa: ASYNC109 (firma de httpcore)
        local_address: str | None = None,
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        last: Exception | None = None
        for ip in await self._checked_ips(host, port):
            try:
                return await self._inner.connect_tcp(
                    ip,
                    port,
                    timeout=timeout,
                    local_address=local_address,
                    socket_options=socket_options,
                )
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as exc:
                last = exc
        assert last is not None
        raise last

    async def connect_unix_socket(
        self,
        path: str,
        timeout: float | None = None,  # noqa: ASYNC109 (firma de httpcore)
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        raise BlockedAddress(path, None, "sockets unix no permitidos")

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


class _PinnedTransport(httpx.AsyncHTTPTransport):
    """`AsyncHTTPTransport` cuyo pool conecta a través de `_PinnedBackend` (sin proxies)."""

    def __init__(self, backend: _PinnedBackend) -> None:
        super().__init__(trust_env=False)
        self._pool = httpcore.AsyncConnectionPool(
            ssl_context=httpx.create_ssl_context(trust_env=False),
            max_connections=100,
            max_keepalive_connections=20,
            keepalive_expiry=5.0,
            network_backend=backend,
        )


# ---------------------------------------------------------------- cliente


def _retry_after(response: httpx.Response) -> float | None:
    value = response.headers.get("Retry-After", "").strip()
    try:
        seconds = float(value)
    except ValueError:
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
        user_agent: str = DEFAULT_USER_AGENT,
        max_redirects: int = 5,
        max_bytes: int = DEFAULT_MAX_BYTES,
        source_stub: str | None = None,
    ) -> None:
        if retries < 0 or max_redirects < 0 or max_bytes < 1:
            raise ValueError("retries, max_redirects y max_bytes deben ser positivos")
        self._allow = _parse_allow(allow)
        self._stub = _parse_stub(source_stub) if source_stub else None
        self._bucket = _bucket_for(rate_limit, rate_key) if rate_limit else None
        self._retries = retries
        self._max_bytes = max_bytes
        self._max_redirects = max_redirects
        backend = _PinnedBackend(resolver or _default_resolver, self._allow, _inner_backend())
        self._client = httpx.AsyncClient(
            transport=_PinnedTransport(backend),
            timeout=httpx.Timeout(timeout),
            follow_redirects=False,  # las redirecciones las sigue `_send` (F6 seg. F2)
            trust_env=False,
            headers={"User-Agent": user_agent, "Accept-Encoding": ACCEPT_ENCODING},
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

    # -------------------------------------------------------------- interno

    async def _check_request(self, request: httpx.Request) -> None:
        """Hook de cada salto (también tras redirección): esquema e IP literal."""
        host = request.url.host
        if request.url.scheme not in ("http", "https"):
            raise BlockedAddress(host or request.url.scheme, None, "esquema no permitido")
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
        return parsed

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
    ) -> httpx.Response:
        parsed = self._validate_url(url)
        if self._stub is not None:
            parsed = _to_stub(self._stub, parsed)
        attempt = 0
        while True:
            if self._bucket is not None:
                wait = self._bucket.reserve(_monotonic())
                if wait > 0:
                    try:
                        await _sleep(wait)
                    except BaseException:  # cancelada o vencida: la ficha no se usó (F6 seg. F50)
                        self._bucket.refund()
                        raise
            request = self._client.build_request(
                method,
                parsed,
                params=params,
                headers=headers,
                json=json,
                data=data,
                content=content,
            )
            try:
                response = await self._send(request, follow, read_at_most)
            except _RETRYABLE_ERRORS:
                if attempt >= self._retries:
                    raise
                await _sleep(_backoff(attempt))
                attempt += 1
                continue
            if response.status_code not in RETRY_STATUSES or attempt >= self._retries:
                return response
            delay = _retry_after(response)
            await _sleep(_backoff(attempt) if delay is None else delay)
            attempt += 1

    async def _send(
        self, request: httpx.Request, follow: bool = True, read_at_most: int | None = None
    ) -> httpx.Response:
        """Envía (y sigue redirecciones si `follow`); lee el cuerpo con el tope de `max_bytes`.

        Las redirecciones se siguen aquí y no en httpx: httpx lee entero el cuerpo de cada
        salto 3xx sin tope (F6 seg. F2). Un salto se cierra sin leer su cuerpo.
        """
        history: list[httpx.Response] = []
        while True:
            response = await self._client.send(request, stream=True, follow_redirects=False)
            response.history = list(history)
            nxt = response.next_request
            if not follow or nxt is None:
                break
            await response.aclose()
            response._content = b""  # el cuerpo del salto no se leyó ni se necesita
            history.append(response)
            if len(history) > self._max_redirects:
                raise httpx.TooManyRedirects("Exceeded maximum allowed redirects.", request=request)
            request = nxt
        try:
            declared = response.headers.get("Content-Length", "")
            if read_at_most is None and declared.isdigit() and int(declared) > self._max_bytes:
                raise ResponseTooLarge(response.url.host, self._max_bytes)
            chunks: list[bytes] = []
            size = 0
            # Se cuentan los bytes ya descomprimidos y de trozo en trozo: frena las bombas.
            async for chunk in decoded_chunks(response):
                size += len(chunk)
                if size > self._max_bytes:
                    raise ResponseTooLarge(response.url.host, self._max_bytes)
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
