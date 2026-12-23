"""Utilidades compartidas por los transforms del paquete `people` (F6b-3, E3).

Toda petición va por `ctx.http` y la clave opcional del usuario solo viaja en la cabecera
`Authorization`: nunca en la URL, en mensajes de error, en el log ni en propiedades. Las
respuestas se limpian antes de crear entidades: sin caracteres de control, bidi ni de ancho cero,
con topes de longitud y de tamaño, y solo URL https sin credenciales. Un paquete no importa a otro.
"""

import json
import math
import re
import time
from typing import Any
from urllib.parse import urlsplit

import httpx

from rastro_sdk.errors import QuotaExhausted

MAX_BODY = 1024 * 1024
MAX_WAIT = 86_400.0
_CTRL = re.compile(r"[\x00-\x1f\x7f]")
# C1, bidi, ancho cero, BOM y separadores de línea: disfrazan un texto al pintarlo.
_HIDDEN = re.compile(r"[\x80-\x9f\u061c\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff\u2028\u2029]")
_DOMAIN = re.compile(r"^(?=.{4,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
_KEY = re.compile(r"^[\x21-\x7e]{1,512}$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}(?:T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2}))?$")


class SourceError(Exception):
    """Error de la fuente que se muestra tal cual en el panel de salida (sin la clave)."""


def text(value: Any, limit: int = 120) -> str | None:
    """Texto limpio y recortado, o None si no es una cadena o queda vacío."""
    if not isinstance(value, str):
        return None
    clean = " ".join(_HIDDEN.sub("", _CTRL.sub(" ", value)).split())
    return clean[:limit].strip() or None


def count(value: Any) -> int | None:
    """Contador entero razonable (no booleano, 0 a mil millones)."""
    ok = isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 10**9
    return value if ok else None


def date(value: Any) -> str | None:
    clean = text(value, 40)
    return clean if clean and _DATE.match(clean) else None


def https_url(value: Any, limit: int = 300) -> str | None:
    """URL https sin credenciales ni espacios; descarta http, javascript:, data: y similares."""
    raw = value.strip() if isinstance(value, str) else ""
    if not raw or len(raw) > limit or _CTRL.search(raw) or _HIDDEN.search(raw) or " " in raw:
        return None
    try:
        parts = urlsplit(raw)
        parts.port  # noqa: B018  (valida el puerto)
    except ValueError:
        return None
    if parts.scheme.lower() != "https" or not parts.hostname or "@" in parts.netloc:
        return None
    return raw


def domain_of(url: str) -> str | None:
    """Dominio (no IP) de una URL ya validada."""
    host = (urlsplit(url).hostname or "").rstrip(".").lower()
    return host if _DOMAIN.match(host) else None


def api_headers(ctx: Any, label: str, extra: dict[str, str]) -> dict[str, str]:
    """Cabeceras de la petición; `Authorization` solo si hay clave y tiene forma de clave."""
    key = getattr(ctx, "api_key", None)
    if not isinstance(key, str) or not key.strip():
        return dict(extra)
    if not _KEY.match(key.strip()):
        raise SourceError(f"la clave de {label} no tiene un formato válido")
    return {**extra, "Authorization": f"Bearer {key.strip()}"}


def _wait(headers: Any) -> float | None:
    """Segundos hasta poder volver: `Retry-After` o `x-ratelimit-reset` (época)."""
    try:
        seconds = float(str(headers.get("retry-after", "")).strip())
    except ValueError:
        try:
            seconds = float(str(headers.get("x-ratelimit-reset", "")).strip()) - time.time()
        except ValueError:
            return None
    return min(max(1.0, seconds), MAX_WAIT) if math.isfinite(seconds) else None


def _exhausted(resp: Any) -> bool:
    h = resp.headers
    if resp.status_code == 429:
        return True
    return resp.status_code == 403 and (
        str(h.get("x-ratelimit-remaining", "")).strip() == "0" or "retry-after" in h
    )


async def get_json(
    ctx: Any,
    url: str,
    *,
    source: str,
    label: str,
    headers: dict[str, str],
    params: dict[str, str] | None = None,
    empty: tuple[int, ...] = (404,),
) -> Any | None:
    """GET con tope de tamaño. Devuelve el JSON, o None si el código está en `empty`.

    429 y 403 con cuota a cero son `QuotaExhausted`; el resto de fallos, `SourceError` con un
    texto propio (nunca el de la excepción ni la URL con datos de la persona)."""
    try:
        resp = await ctx.http.get(url, params=params, headers=headers)
    except httpx.HTTPError as exc:
        raise SourceError(f"{label} no responde ({type(exc).__name__})") from None
    if _exhausted(resp):
        raise QuotaExhausted(source, _wait(resp.headers))
    if resp.status_code in empty:
        return None
    if resp.status_code == 401:
        raise SourceError(f"{label} rechazó la clave (401)")
    if resp.status_code != 200:
        raise SourceError(f"{label} respondió {resp.status_code}")
    if len(resp.content) > MAX_BODY:
        raise SourceError(f"{label} devolvió una respuesta demasiado grande")
    try:
        return json.loads(resp.content)
    except (ValueError, RecursionError):
        raise SourceError(f"{label} no devolvió JSON válido") from None


def dump(data: Any) -> bytes:
    return json.dumps(data, ensure_ascii=False, sort_keys=True).encode()
