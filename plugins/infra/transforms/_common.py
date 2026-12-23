"""Utilidades compartidas por los transforms del paquete `infra`.

Toda petición va por `ctx.http` (el cliente común con protección SSRF, rate limit y reintentos) y
su respuesta se registra con `ctx.raw()`. Un 429 o 402 de la fuente se convierte en
`QuotaExhausted` (error `source_quota` del núcleo, F6b-1 D6). Un paquete no importa a otro: esto
es una copia adaptada de `core`.
"""

import json
import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

from rastro_sdk.errors import QuotaExhausted

PACKAGE = "infra"
MAX_WAIT = 86400.0

BodyHint = Callable[[Any], float | None]


class SourceError(Exception):
    """Error de la fuente que se muestra tal cual en el panel de salida."""


def _host(url: str) -> str:
    """`host[:puerto]` para los mensajes de error: sin credenciales, ruta ni consulta."""
    return origin(url).split("://", 1)[-1] or "la fuente"


def origin(url: str) -> str:
    """`scheme://host[:puerto]` de una URL: sin credenciales, ruta ni consulta (F6 · F6)."""
    parts = urlsplit(url)
    try:
        port = f":{parts.port}" if parts.port else ""
    except ValueError:
        port = ""
    host = parts.hostname or ""
    return f"{parts.scheme}://{'[' + host + ']' if ':' in host else host}{port}"


def seconds_to_utc_midnight(now: datetime | None = None) -> float:
    now = now or datetime.now(UTC)
    tomorrow = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return float((tomorrow - now).total_seconds())


def _positive(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return min(number, MAX_WAIT) if number > 0 else None


def retry_after(resp: Any, body_hint: BodyHint | None = None) -> float | None:
    """Segundos de espera: `Retry-After`, `x-limited-for` o lo que diga el cuerpo (si se sabe)."""
    for header in ("retry-after", "x-limited-for"):
        raw = str(resp.headers.get(header, "")).strip().removesuffix("s")
        if (wait := _positive(raw)) is not None:
            return wait
    if body_hint is not None:
        try:
            return body_hint(resp)
        except (ValueError, TypeError, KeyError):
            return None
    return None


async def fetch(
    ctx: Any,
    url: str,
    *,
    source: str,
    params: dict[str, str] | None = None,
    headers: dict[str, str] | None = None,
    quota_codes: tuple[int, ...] = (429,),
    body_hint: BodyHint | None = None,
    record: bool = True,
    raw_url: str | None = None,
    key_name: str | None = None,
) -> Any:
    """GET que registra la respuesta en bruto y da `QuotaExhausted` si la fuente limita.

    Con `key_name` (se envió una clave opcional), un 401 o 403 es «clave rechazada» con un texto
    propio: el de la fuente podría repetir la clave.
    """
    resp = await ctx.http.get(url, params=params, headers=headers)
    if record:
        ctx.raw(resp.content, raw_url or str(resp.url))
    if resp.status_code in quota_codes:
        raise QuotaExhausted(f"{PACKAGE}.{source}", retry_after(resp, body_hint))
    if key_name and resp.status_code in (401, 403):
        raise SourceError(f"clave de {key_name} rechazada: revísala en los ajustes de credenciales")
    return resp


def optional_key(ctx: Any, header: str, prefix: str = "") -> dict[str, str]:
    """Cabecera con la clave opcional del usuario; vacía si no hay (nunca va en la URL)."""
    key = getattr(ctx, "api_key", None)
    return {header: f"{prefix}{key.strip()}"} if isinstance(key, str) and key.strip() else {}


def decode_json(resp: Any, url: str) -> Any:
    try:
        return json.loads(resp.content)
    except (ValueError, RecursionError):
        raise SourceError(f"{_host(url)} no devolvió JSON válido") from None


async def get_json(
    ctx: Any,
    url: str,
    *,
    source: str,
    params: dict[str, str] | None = None,
    headers: dict[str, str] | None = None,
    missing_ok: bool = False,
    quota_codes: tuple[int, ...] = (429,),
    body_hint: BodyHint | None = None,
    record: bool = True,
    raw_url: str | None = None,
    key_name: str | None = None,
) -> Any:
    """GET que devuelve el JSON. Con `missing_ok`, un 404 devuelve `None` (sin datos)."""
    resp = await fetch(
        ctx,
        url,
        source=source,
        params=params,
        headers=headers,
        quota_codes=quota_codes,
        body_hint=body_hint,
        record=record,
        raw_url=raw_url,
        key_name=key_name,
    )
    if missing_ok and resp.status_code == 404:
        return None
    if resp.status_code != 200:
        raise SourceError(f"{_host(url)} respondió {resp.status_code}")
    return decode_json(resp, url)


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


_LABEL = re.compile(r"^[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9_])?$")


def dns_name(value: str, what: str = "un nombre DNS") -> str:
    """Nombre DNS válido en minúsculas, sin punto final y en punycode; `SourceError` si no lo es."""
    text = clean_name(value)
    try:
        ascii_name = text if text.isascii() else text.encode("idna").decode("ascii")
    except UnicodeError:
        raise SourceError(f"{value!r} no es {what}") from None
    if not ascii_name or len(ascii_name) > 253:
        raise SourceError(f"{value!r} no es {what}")
    if not all(_LABEL.fullmatch(label) for label in ascii_name.split(".")):
        raise SourceError(f"{value!r} no es {what}")
    return ascii_name


_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}")


def day(value: Any) -> str | None:
    """`AAAA-MM-DD` de una fecha ISO en texto; `None` si no tiene esa forma."""
    m = _DATE.match(value) if isinstance(value, str) else None
    return m.group(0) if m else None


def ms_day(value: Any) -> str | None:
    """`AAAA-MM-DD` de una marca Unix en milisegundos; `None` si falta, es 0 o no es razonable."""
    if isinstance(value, bool) or not isinstance(value, int | float) or value <= 0:
        return None
    try:
        return datetime.fromtimestamp(value / 1000, UTC).strftime("%Y-%m-%d")
    except (OverflowError, OSError, ValueError):
        return None
