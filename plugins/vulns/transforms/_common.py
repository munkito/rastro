"""Utilidades compartidas por los transforms del paquete vulns.

Toda petición va por `ctx.http` y su respuesta se registra con `ctx.raw()`. Un 429 o 402 de la
fuente es `QuotaExhausted` (error de job `source_quota`), no un error cualquiera.
"""

import json
import re
from typing import Any

from rastro_sdk.errors import QuotaExhausted

MAX_JSON_BYTES = 20 * 1024 * 1024
CVE_RE = re.compile(r"CVE-[0-9]{4}-[0-9]{4,19}")
PACKAGE = "vulns"


class SourceError(Exception):
    """Error de la fuente que se muestra tal cual en el panel de salida."""


def normalize_cve(value: str) -> str:
    """CVE en mayúsculas sin espacios de pegado; otra cosa es un error antes de pedir nada."""
    cve = value.strip(" ").upper()
    if not CVE_RE.fullmatch(cve):
        raise SourceError(f"{value!r} no es un identificador CVE")
    return cve


def _host(url: str) -> str:
    return url.split("/")[2] if "://" in url else url


def _retry_after(resp: Any) -> float | None:
    raw = str(resp.headers.get("retry-after", "")).strip()
    return float(raw) if re.fullmatch(r"[0-9]{1,7}", raw) else None


async def get_json(
    ctx: Any,
    url: str,
    source: str,
    *,
    params: dict[str, str] | None = None,
    missing_ok: bool = False,
) -> Any:
    """GET que devuelve el JSON. Con `missing_ok`, un 404 devuelve `None` (sin datos)."""
    resp = await ctx.http.get(url, params=params)
    ctx.raw(resp.content, str(resp.url))
    if resp.status_code in (429, 402):
        raise QuotaExhausted(f"{PACKAGE}.{source}", _retry_after(resp))
    if missing_ok and resp.status_code == 404:
        return None
    if resp.status_code != 200:
        raise SourceError(f"{_host(url)} respondió {resp.status_code}")
    if len(resp.content) > MAX_JSON_BYTES:
        raise SourceError(f"{_host(url)} devolvió una respuesta demasiado grande")
    try:
        return json.loads(resp.content)
    except ValueError:
        raise SourceError(f"{_host(url)} no devolvió JSON válido") from None
