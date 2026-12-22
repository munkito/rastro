"""Utilidades compartidas por los transforms del paquete core.

Toda petición va por `ctx.http` (el cliente común con protección SSRF, rate limit y reintentos) y
su respuesta se registra con `ctx.raw()` (SHA-256 en la procedencia y, si el caso lo pide, copia).
"""

import json
from typing import Any
from urllib.parse import urlsplit

MAX_JSON_BYTES = 20 * 1024 * 1024


class SourceError(Exception):
    """Error de la fuente que se muestra tal cual en el panel de salida."""


async def get_json(
    ctx: Any,
    url: str,
    *,
    params: dict[str, str] | None = None,
    headers: dict[str, str] | None = None,
    missing_ok: bool = False,
    raw_url: str | None = None,
) -> Any:
    """GET que devuelve el JSON. Con `missing_ok`, un 404 devuelve `None` (sin datos)."""
    resp = await ctx.http.get(url, params=params, headers=headers)
    ctx.raw(resp.content, raw_url or str(resp.url))
    if missing_ok and resp.status_code == 404:
        return None
    if resp.status_code != 200:
        raise SourceError(f"{_host(url)} respondió {resp.status_code}")
    try:
        return json.loads(resp.content)
    except ValueError:
        raise SourceError(f"{_host(url)} no devolvió JSON válido") from None


def origin(url: str) -> str:
    """`scheme://host[:puerto]` de una URL: sin credenciales, ruta ni consulta (F6 · F6)."""
    parts = urlsplit(url)
    try:
        port = f":{parts.port}" if parts.port else ""
    except ValueError:
        port = ""
    host = parts.hostname or ""
    return f"{parts.scheme}://{'[' + host + ']' if ':' in host else host}{port}"


def _host(url: str) -> str:
    """`host[:puerto]` para los mensajes de error: sin credenciales, ruta ni consulta."""
    return origin(url).split("://", 1)[-1] or "la fuente"


def dedupe(items: list[Any], key: Any = None) -> list[Any]:
    seen: set[Any] = set()
    out = []
    for it in items:
        k = key(it) if key else it
        if k not in seen:
            seen.add(k)
            out.append(it)
    return out


def clean_name(name: str) -> str:
    """Nombre DNS sin punto final y en minúsculas."""
    return name.strip().rstrip(".").lower()
