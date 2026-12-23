"""Descarga de los ficheros de un conjunto de datos (F6b-1 D2; ADR 0015 punto 4).

Todo por `SafeClient` (anti-SSRF sin rebinding): solo `https`, el host inicial en los `hosts`
del manifiesto, redirecciones solo a `https` (5 como mucho; cualquier host público), tope
`max_bytes` contado al leer los bytes ya descomprimidos y cuerpo escrito en streaming a un
fichero temporal. El plazo total lo pone quien llama (`refresh.py`).

Los errores (`FetchError`) llevan un texto para el admin: host y motivo, nunca la URL entera
(puede llevar un token público como el de la UE) ni el cuerpo.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import IO
from urllib.parse import urlsplit

import httpx

from rastro_api.core.datasets.registry import DatasetEntry
from rastro_api.core.transforms.http import (
    BlockedAddress,
    RateLimitBusy,
    ResponseTooLarge,
    SafeClient,
)
from rastro_api.core.transforms.source_limits import gate_for, user_agent_for
from rastro_sdk.errors import QuotaExhausted

MAX_REDIRECTS = 5
# modo daily: la API de sumarios del BOE da 400 con `Accept: */*` (aviso de E4)
DAILY_ACCEPT = "application/xml, application/json;q=0.9"
REQUEST_TIMEOUT = 120.0  # por lectura; el plazo total (10 min) lo pone `refresh.py`


class FetchError(Exception):
    """Fallo de descarga, con un texto apto para `datasets.last_error`."""


@dataclass(frozen=True)
class FetchResult:
    unchanged: bool
    etag: str | None
    last_modified: str | None
    size: int


class BudgetExceeded(Exception):
    pass


class Budget:
    """Tope de bytes de varias descargas juntas (los ficheros de un día del modo `daily`)."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.used = 0


class _BudgetSink:
    """Fichero de destino que cuenta lo escrito contra un `Budget` y corta al pasarse. Un
    reintento de `SafeClient` (`seek(0)` + `truncate()`) devuelve lo contado de este fichero."""

    def __init__(self, sink: IO[bytes], budget: Budget) -> None:
        self._sink, self._budget, self._mine = sink, budget, 0

    def write(self, chunk: bytes) -> int:
        if self._budget.used + len(chunk) > self._budget.limit:
            raise BudgetExceeded
        self._budget.used += len(chunk)
        self._mine += len(chunk)
        return self._sink.write(chunk)

    def seek(self, pos: int, whence: int = 0) -> int:
        return self._sink.seek(pos, whence)

    def truncate(self, size: int | None = None) -> int:
        self._budget.used -= self._mine
        self._mine = 0
        return self._sink.truncate(size)

    def tell(self) -> int:
        return self._sink.tell()


def _host(url: str) -> str:
    try:
        return urlsplit(url).hostname or "?"
    except ValueError:
        return "?"


def check_url(url: str, hosts: tuple[str, ...]) -> None:
    """La URL inicial: `https`, sin credenciales ni otro puerto y con el host declarado."""
    try:
        parts = urlsplit(url)
        host, port = parts.hostname, parts.port
    except ValueError:
        raise FetchError("URL mal formada") from None
    if parts.scheme != "https":
        raise FetchError(f"solo https ({host or '?'})")
    if parts.username or parts.password or port not in (None, 443):
        raise FetchError(f"URL con credenciales u otro puerto ({host})")
    if host not in hosts:
        raise FetchError(f"el host {host} no está en los hosts del conjunto")


def make_client(
    entry: DatasetEntry,
    *,
    contact_email: str | None,
    source_stub: str | None = None,
    allow: tuple[str, ...] = (),
    redis: object = None,
    max_bytes: int | None = None,
) -> SafeClient:
    """Cliente de un conjunto: `https_only`, su tope y el User-Agent y los límites de su fuente.
    Sin correo y con una fuente `user_agent: contact`, `ContactEmailMissing` antes de nada."""
    ua = user_agent_for(entry.source, contact_email)
    return SafeClient(
        timeout=REQUEST_TIMEOUT,
        retries=1,
        max_redirects=MAX_REDIRECTS,
        max_bytes=max_bytes or entry.spec.max_bytes,
        https_only=True,
        source_stub=source_stub,
        allow=allow if source_stub else (),
        gate=gate_for(entry.source, redis),  # type: ignore[arg-type]
        user_agent=ua,
    )


def _explain(exc: Exception, host: str) -> FetchError:
    if isinstance(exc, ResponseTooLarge):
        return FetchError(f"la descarga de {exc.host} pasa del tope de {exc.limit} bytes")
    if isinstance(exc, BlockedAddress):
        return FetchError(f"destino bloqueado: {exc}")
    if isinstance(exc, httpx.TooManyRedirects):
        return FetchError(f"demasiadas redirecciones desde {host}")
    if isinstance(exc, QuotaExhausted | RateLimitBusy):
        return FetchError(str(exc))
    if isinstance(exc, httpx.DecodingError):
        return FetchError(f"respuesta comprimida no válida de {host}")
    if isinstance(exc, httpx.HTTPError):
        return FetchError(f"error de red con {host} ({type(exc).__name__})")
    return FetchError(f"error al descargar de {host} ({type(exc).__name__})")


async def download(
    client: SafeClient,
    url: str,
    hosts: tuple[str, ...],
    dest: Path,
    *,
    etag: str | None = None,
    last_modified: str | None = None,
    accept: str | None = None,
    budget: Budget | None = None,
    auth: Mapping[str, str] | None = None,
) -> FetchResult:
    """Descarga `url` en `dest`. Con `etag`/`last_modified` pide la descarga condicional: un
    304 (o el mismo `ETag`) es `unchanged` y `dest` queda vacío. Con `budget`, lo descargado
    cuenta contra ese tope común y la descarga se corta al pasarlo."""
    check_url(url, hosts)
    host = _host(url)
    headers = {"Accept": accept} if accept else {}
    headers.update(auth or {})  # modo file con clave (F6b-3): nunca va a los errores
    if etag:
        headers["If-None-Match"] = etag
    if last_modified:
        headers["If-Modified-Since"] = last_modified
    try:
        with dest.open("wb") as raw:
            sink = _BudgetSink(raw, budget) if budget is not None else raw
            response = await client.download(url, sink, headers=headers)  # type: ignore[arg-type]
            size = sink.tell()
    except FetchError:
        raise
    except BudgetExceeded:
        assert budget is not None
        raise FetchError(f"las descargas del día pasan del tope de {budget.limit} bytes") from None
    except Exception as exc:
        raise _explain(exc, host) from None
    new_etag = response.headers.get("ETag")
    new_lm = response.headers.get("Last-Modified")
    if response.status_code == 304 or (etag and new_etag == etag and size == 0):
        return FetchResult(True, etag, last_modified, 0)
    if auth and response.status_code in (401, 403):
        raise FetchError(f"{host} rechazó la clave (HTTP {response.status_code})")
    if response.status_code != 200:
        raise FetchError(f"{host} respondió HTTP {response.status_code}")
    if etag and new_etag == etag:
        return FetchResult(True, etag, last_modified, size)
    return FetchResult(
        False, (new_etag or None) and new_etag[:512], (new_lm or None) and new_lm[:128], size
    )


async def head_last_modified(
    client: SafeClient, url: str, hosts: tuple[str, ...], *, auth: Mapping[str, str] | None = None
) -> str | None:
    """`Last-Modified` de `url` con un `HEAD` (no gasta descargas de GeoLite2). Un estado que no
    sea 200 es `FetchError` (401/403: clave rechazada)."""
    check_url(url, hosts)
    host = _host(url)
    try:
        response = await client.head(url, headers=dict(auth or {}))
    except Exception as exc:
        raise _explain(exc, host) from None
    if response.status_code in (401, 403):
        raise FetchError(f"{host} rechazó la clave (HTTP {response.status_code})")
    if response.status_code != 200:
        raise FetchError(f"{host} respondió HTTP {response.status_code}")
    value = response.headers.get("Last-Modified")
    return value[:128] if value else None


async def fetch_bytes(
    client: SafeClient, url: str, hosts: tuple[str, ...], *, max_bytes: int | None = None
) -> bytes:
    """La `fetch` que recibe `urls_for_day`: solo a `hosts`, con el tope del conjunto (o
    `max_bytes`, si es menor) y `Accept: DAILY_ACCEPT`. Un 404 devuelve su cuerpo (un día sin
    publicación: el analizador del paquete decide); otro estado que no sea 200 es `FetchError`."""
    check_url(url, hosts)
    try:
        response = await client.get(url, headers={"Accept": DAILY_ACCEPT}, read_at_most=max_bytes)
    except Exception as exc:
        raise _explain(exc, _host(url)) from None
    if max_bytes is not None and len(response.content) > max_bytes:
        raise FetchError(f"el índice del día de {_host(url)} pasa del tope de {max_bytes} bytes")
    if response.status_code not in (200, 404):
        raise FetchError(f"{_host(url)} respondió HTTP {response.status_code}")
    return response.content
