"""Utilidades compartidas por los transforms del paquete `registries`.

Toda petición va por `ctx.http` (cliente común con SSRF, límites por fuente y reintentos) y su
respuesta se registra con `ctx.raw()`. Un 429 o 402 de la fuente es `QuotaExhausted` (error de job
`source_quota`), nunca un error genérico. Los parámetros de URL van siempre por `params`.
"""

import json
import re
from collections.abc import Mapping
from typing import Any

from rastro_sdk.errors import QuotaExhausted

MAX_NAME = 300
PACKAGE = "registries"
MIN_SCORE_RANGE = (60, 100)


class SourceError(Exception):
    """Error de la fuente que se muestra tal cual en el panel de salida."""


def retry_after(headers: Mapping[str, str]) -> float | None:
    """Segundos de `Retry-After` (solo la forma numérica; la fecha HTTP se ignora)."""
    raw = headers.get("retry-after", "").strip()
    return float(raw) if re.fullmatch(r"\d{1,7}", raw) else None


async def get_json(
    ctx: Any,
    url: str,
    *,
    source: str,
    params: Mapping[str, str] | None = None,
    headers: Mapping[str, str] | None = None,
    errors: Mapping[int, str] | None = None,
    missing_ok: bool = False,
) -> Any:
    """GET que devuelve el JSON. `source` es el id de la fuente (`registries.<source>`).

    Con `missing_ok`, un 404 devuelve None. `errors` da el texto de ciertos códigos."""
    resp = await ctx.http.get(
        url, params=dict(params) if params else None, headers=dict(headers) if headers else None
    )
    ctx.raw(resp.content, str(resp.url))
    code = resp.status_code
    if code in (402, 429):
        raise QuotaExhausted(f"{PACKAGE}.{source}", retry_after(resp.headers))
    if missing_ok and code == 404:
        return None
    if code != 200:
        raise SourceError((errors or {}).get(code) or f"{source} respondió {code}")
    try:
        return json.loads(resp.content)
    except (ValueError, RecursionError):
        raise SourceError(f"{source} no devolvió JSON válido") from None


def entity_name(entity: Any) -> str:
    """Nombre de la entidad de entrada, con espacios simples. Error si está vacío o es enorme."""
    name = " ".join(str(entity.value).split())
    if not name:
        raise SourceError("la entidad no tiene nombre")
    if len(name) > MAX_NAME:
        raise SourceError(f"el nombre es demasiado largo (más de {MAX_NAME} caracteres)")
    return name


def check_min_score(ctx: Any) -> int:
    """`min_score` del transform, entre 60 y 100 (si no, error de configuración)."""
    raw = ctx.settings.get("min_score", 90)
    low, high = MIN_SCORE_RANGE
    if isinstance(raw, bool) or not isinstance(raw, int) or not low <= raw <= high:
        raise SourceError(f"min_score debe ser un entero entre {low} y {high}")
    return raw


def compact(props: Mapping[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in props.items() if v not in (None, "", [], {})}


def dedupe(items: list[Any], key: Any = None) -> list[Any]:
    seen: set[Any] = set()
    out = []
    for it in items:
        k = key(it) if key else it
        if k not in seen:
            seen.add(k)
            out.append(it)
    return out
