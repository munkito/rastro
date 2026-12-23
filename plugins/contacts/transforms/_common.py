"""Utilidades compartidas por los transforms del paquete `contacts` (F6b-3).

Toda petición va por `ctx.http` y la respuesta se registra con `ctx.raw()` **resumida**: nunca el
cuerpo en bruto (puede repetir el término buscado o datos que no se guardan). La clave del usuario
y el término (correo, nombre) no aparecen en la URL de procedencia, en los errores ni en el
registro: los errores de red se sustituyen por textos propios. Un 429 (o 402) es `QuotaExhausted`.
Un paquete no importa a otro: esto es una copia adaptada de `threatintel`.
"""

import json
import math
import re
from typing import Any

import httpx

from rastro_sdk.errors import QuotaExhausted

PACKAGE = "contacts"
MAX_BODY = 1024 * 1024
MAX_WAIT = 86_400.0
MAX_TERM = 200
MAX_TEXT = 120
_CTRL = re.compile(r"[\x00-\x1f\x7f]")
# C1, bidi (sobrescritura, aislamiento y marcas), anchura cero, BOM y separadores de línea
_HIDDEN_RANGES = (
    (0x80, 0x9F),
    (0x61C, 0x61C),
    (0x200B, 0x200F),
    (0x202A, 0x202E),
    (0x2060, 0x2069),
    (0xFEFF, 0xFEFF),
    (0x2028, 0x2029),
)
_HIDDEN = re.compile("[" + "".join(f"{chr(lo)}-{chr(hi)}" for lo, hi in _HIDDEN_RANGES) + "]")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}(?:$|[T ])")
_LABEL = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_TLD = re.compile(r"^(?:[a-z]{2,63}|xn--[a-z0-9-]{1,59})$")
EMAIL = re.compile(r"^[A-Za-z0-9._%+'-]{1,64}@[A-Za-z0-9.-]{1,253}\.[A-Za-z0-9-]{2,63}$")


class SourceError(Exception):
    """Error de la fuente que se muestra tal cual en el panel de salida (sin clave ni término)."""


def text(value: Any, limit: int = MAX_TEXT) -> str | None:
    """Texto sin controles ni caracteres ocultos, con espacios colapsados y recortado."""
    if not isinstance(value, str):
        return None
    clean = " ".join(_HIDDEN.sub("", _CTRL.sub(" ", value)).split())[:limit]
    return clean or None


def number(value: Any, low: int = 0, high: int = 100) -> int | None:
    """Entero dentro de un rango; un booleano o un texto no valen."""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, int) and not isinstance(value, bool) and low <= value <= high:
        return value
    return None


def dict_rows(value: Any) -> list[dict[str, Any]]:
    return [r for r in value if isinstance(r, dict)] if isinstance(value, list) else []


def email(value: Any) -> str | None:
    """Correo en minúsculas si tiene forma de correo y ningún carácter oculto; si no, `None`."""
    if not isinstance(value, str) or len(value) > 254:
        return None
    if _CTRL.search(value) or _HIDDEN.search(value):
        return None
    candidate = value.strip()
    if not EMAIL.fullmatch(candidate) or ".." in candidate or candidate.count("@") != 1:
        return None
    return candidate.lower()


def domain(value: Any) -> str | None:
    """Nombre de dominio en minúsculas y sin punto final, o `None` si no tiene forma de dominio."""
    if not isinstance(value, str) or not value.isascii() or len(value) > 254:
        return None
    name = value.strip(" ").lower().removesuffix(".")
    if not name or len(name) > 253:
        return None
    labels = name.split(".")
    if len(labels) < 2 or not all(_LABEL.fullmatch(p) for p in labels):
        return None
    return name if _TLD.fullmatch(labels[-1]) else None


def term(value: Any) -> str:
    """Término de búsqueda limpio (1 a 200 caracteres) o `SourceError`; un correo, con su forma."""
    raw = value if isinstance(value, str) else ""
    if _CTRL.search(raw.strip()) or _HIDDEN.search(raw):
        raise SourceError("el término de búsqueda lleva caracteres de control u ocultos")
    clean = " ".join(raw.split())
    if not clean or len(clean) > MAX_TERM:
        raise SourceError(f"el término de búsqueda debe tener de 1 a {MAX_TERM} caracteres")
    if "@" in clean and email(clean) is None:
        raise SourceError("el término parece un correo pero no es una dirección de correo válida")
    return clean


def require_key(ctx: Any, label: str) -> str:
    key = str(ctx.api_key or "").strip()  # una clave en blanco es como no tenerla
    if not key:
        raise SourceError(f"falta la clave de {label}: añádela en los ajustes de credenciales")
    return key


def _wait(resp: Any) -> float | None:
    try:
        seconds = float(str(resp.headers.get("retry-after", "")).strip().removesuffix("s"))
    except ValueError:
        return None
    return min(seconds, MAX_WAIT) if math.isfinite(seconds) and seconds > 0 else None


async def call(
    ctx: Any,
    method: str,
    url: str,
    *,
    source: str,
    label: str,
    headers: dict[str, str] | None = None,
    params: dict[str, str] | None = None,
    json_body: dict[str, Any] | None = None,
    ok: tuple[int, ...] = (200,),
) -> Any:
    """Una petición con clave. Devuelve la respuesta si su código está en `ok`; si no, un error."""
    try:
        if method == "POST":
            resp = await ctx.http.post(url, json=json_body, headers=headers)
        else:
            resp = await ctx.http.get(url, params=params, headers=headers)
    except httpx.HTTPError:
        raise SourceError(f"no se pudo contactar con {label}") from None
    code = resp.status_code
    if code in (429, 402):
        raise QuotaExhausted(f"{PACKAGE}.{source}", _wait(resp))
    if code in (401, 403):
        raise SourceError(f"clave de {label} rechazada")
    if code not in ok:
        raise SourceError(f"{label} respondió {code}")
    return resp


def body_json(resp: Any, label: str) -> Any:
    """Cuerpo JSON de una respuesta, con tope de tamaño; `SourceError` si no es JSON."""
    if len(resp.content) > MAX_BODY:
        raise SourceError(f"{label} devolvió una respuesta demasiado grande")
    try:
        return json.loads(resp.content)
    except (ValueError, RecursionError):
        raise SourceError(f"{label} no devolvió JSON válido") from None


def record(ctx: Any, summary: Any, provenance_url: str) -> None:
    """Registra un resumen minimizado (nunca el cuerpo en bruto) con la URL con marcadores."""
    ctx.raw(json.dumps(summary, ensure_ascii=False, sort_keys=True).encode(), provenance_url)


def domains_out(ctx: Any, rows: list[tuple[Any, Any, Any]], label: str, found_by: str) -> list[Any]:
    """`rastro.Domain` de las filas `(dominio, alta, registrador)`, válidas y sin repetir."""
    out: list[Any] = []
    seen: set[str] = set()
    for raw_name, created, registrar in rows:
        name = domain(raw_name)
        if name is None or name in seen:
            continue
        seen.add(name)
        day = created.strip() if isinstance(created, str) else ""
        props = {
            "created_date": day[:10] if _DATE.match(day) else None,
            "registrar": text(registrar, 120),
        }
        out.append(
            ctx.entity(
                "rastro.Domain",
                name,
                link_label=found_by,
                properties={k: v for k, v in props.items() if v},
            )
        )
        if len(out) >= max(0, int(ctx.limit)):
            break
    ctx.log("info", f"{len(out)} dominios de {label}")
    return out
