"""Servidores remotos: URL válida, lectura y prueba del manifiesto (F6 · E3).

La petición sale por el cliente común con protección SSRF (sin fuentes simuladas): un servidor en
la red interna solo se alcanza si está en `RASTRO_EGRESS_ALLOW`. El token va en la cabecera y no
aparece en ningún mensaje de error.
"""

import re
from collections.abc import Container, Sequence
from dataclasses import dataclass
from typing import Any

import httpx

from rastro_api.core.transforms.http import BlockedAddress, ResponseTooLarge, SafeClient
from rastro_api.core.transforms.remote_manifest import (
    MAX_MANIFEST_BYTES,
    ManifestError,
    parse_manifest,
)
from rastro_api.core.transforms.remote_run import TOKEN_REJECTED, redact_token

MAX_URL_CHARS = 2048
MANIFEST_TIMEOUT = 15.0
_CONTROL = re.compile(r"[\x00-\x20\x7f]")


def normalize_url(url: str) -> str:
    """URL base del servidor: http(s), con host, sin usuario ni contraseña, sin consulta ni
    fragmento y como mucho 2048 caracteres. Sin la barra final. ValueError con el motivo."""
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
    if parsed.query or parsed.fragment or "?" in url or "#" in url:
        raise ValueError("url_query")
    return url.rstrip("/")


def manifest_url(base_url: str) -> str:
    return f"{base_url.rstrip('/')}/manifest"


@dataclass(frozen=True)
class FetchResult:
    status: int | None
    body: bytes | None
    error: str | None


async def _get_manifest(url: str, token: str, allow: Sequence[str]) -> FetchResult:
    try:
        async with SafeClient(
            timeout=MANIFEST_TIMEOUT, retries=1, allow=allow, max_bytes=MAX_MANIFEST_BYTES
        ) as http:
            headers = {"Authorization": f"Bearer {token}"} if token else {}
            r = await http.get(manifest_url(url), headers=headers)
    except BlockedAddress as exc:
        return FetchResult(None, None, f"destino bloqueado: {exc.host}")
    except ResponseTooLarge:
        return FetchResult(None, None, "el manifiesto pesa más de 1 MiB")
    except (httpx.HTTPError, ValueError) as exc:
        msg = f"no se pudo contactar con el servidor remoto ({type(exc).__name__})"
        return FetchResult(None, None, redact_token(msg, token))
    if r.status_code == 401:
        return FetchResult(401, None, TOKEN_REJECTED)
    if r.status_code != 200:
        return FetchResult(r.status_code, None, f"el servidor remoto respondió {r.status_code}")
    return FetchResult(200, r.content, None)


async def read_manifest(
    url: str, token: str, allow: Sequence[str], catalog: Container[str]
) -> tuple[dict[str, Any], list[str]]:
    """(manifiesto normalizado, avisos). `ManifestError` si no se pudo leer o no vale."""
    got = await _get_manifest(url, token, allow)
    if got.error is not None or got.body is None:
        raise ManifestError(got.error or "respuesta vacía")
    return parse_manifest(got.body, catalog)


async def probe(
    url: str, token: str, allow: Sequence[str], catalog: Container[str]
) -> dict[str, Any]:
    """Prueba de conexión: no guarda nada."""
    got = await _get_manifest(url, token, allow)
    out: dict[str, Any] = {"ok": False, "status": got.status, "error": got.error}
    if got.body is None:
        return out
    try:
        manifest, warnings = parse_manifest(got.body, catalog)
    except ManifestError as exc:
        out["error"] = str(exc)
        return out
    out.update(ok=True, transforms=len(manifest["transforms"]), warnings=warnings)
    return out
