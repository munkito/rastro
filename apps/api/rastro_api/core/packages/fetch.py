"""Descarga de un paquete (y su firma) desde una URL, por el cliente común con protección SSRF.

Como cualquier petición saliente: solo http(s), sin usuario ni contraseña en la URL, la red
interna solo si está en `RASTRO_EGRESS_ALLOW`, y un tope de tamaño medido al leer. La URL que se
guarda y se audita va sin consulta ni fragmento (podría llevar un token de descarga).
"""

import asyncio
import re
from collections.abc import Sequence

import httpx

from rastro_api.core.transforms.http import BlockedAddress, ResponseTooLarge, SafeClient

MAX_URL_CHARS = 2048
FETCH_TIMEOUT = 30.0  # por conexión y por lectura: no limita el total
# Plazo total de una descarga (F41): un servidor que gotea un byte cada pocos segundos no tiene
# por qué agotar nunca los tiempos por lectura. Decidido por Claude.
FETCH_DEADLINE = 60.0
_CONTROL = re.compile(r"[\x00-\x20\x7f]")


class FetchError(Exception):
    def __init__(self, code: str, message: str, status: int = 422) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def check_url(url: str) -> str:
    """La URL si es http(s) con host y sin credenciales; ValueError con el motivo si no."""
    if len(url) > MAX_URL_CHARS or _CONTROL.search(url):
        raise ValueError("url_invalid")
    try:
        parsed = httpx.URL(url)
    except (httpx.InvalidURL, TypeError):
        raise ValueError("url_invalid") from None
    if parsed.scheme not in ("http", "https") or not parsed.host:
        raise ValueError("url_scheme")
    if parsed.userinfo:
        raise ValueError("url_userinfo")
    return url


def public_url(url: str) -> str:
    """La URL sin consulta ni fragmento: es la que se guarda y se audita."""
    return str(httpx.URL(url).copy_with(query=None, fragment=None))


async def download(url: str, *, max_bytes: int, allow: Sequence[str], what: str) -> bytes:
    try:
        async with (
            asyncio.timeout(FETCH_DEADLINE),
            SafeClient(timeout=FETCH_TIMEOUT, retries=1, allow=allow, max_bytes=max_bytes) as http,
        ):
            r = await http.get(url)
    except BlockedAddress as exc:
        raise FetchError("url_blocked", f"{what}: destino bloqueado ({exc.host})") from None
    except ResponseTooLarge:
        raise FetchError(
            "package_too_large", f"{what}: pesa más de {max_bytes} bytes", 413
        ) from None
    except TimeoutError:
        raise FetchError(
            "download_failed", f"{what}: se superó el plazo de {FETCH_DEADLINE:g} s"
        ) from None
    except (httpx.HTTPError, ValueError) as exc:
        raise FetchError(
            "download_failed", f"{what}: no se pudo descargar ({type(exc).__name__})"
        ) from None
    if r.status_code != 200:
        raise FetchError("download_failed", f"{what}: el servidor respondió {r.status_code}")
    return r.content
