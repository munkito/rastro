"""Utilidades compartidas por los transforms del paquete `threatintel` (F6b-2, E3).

Toda petición va por `ctx.http` (cliente común con protección SSRF, límite de ritmo y reintentos)
y su respuesta se registra con `ctx.raw()`. La clave del usuario solo viaja en una cabecera (o,
en Pulsedive, en el parámetro `key`): nunca en mensajes de error, registros, propiedades ni en
la URL que se pasa a `ctx.raw()`. Un 429 de la fuente se convierte en `QuotaExhausted`
(`source_quota`). Un paquete no importa a otro: esto es una copia adaptada de `infra`/`core`.
"""

import ipaddress
import json
import re
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

from rastro_sdk.errors import QuotaExhausted

PACKAGE = "threatintel"
MAX_WAIT = 86400.0
MAX_ENTITIES = 50
MAX_TEXT = 255
HEX_LENGTHS = {32: "md5", 40: "sha1", 64: "sha256"}
HASH_TYPES = ["rastro.Hash", "rastro.MD5Hash", "rastro.SHA1Hash", "rastro.SHA256Hash"]
IP_TYPES = ["rastro.IPv4Address", "rastro.IPv6Address"]
_HEX = re.compile(r"^[0-9a-f]+$")
_URL = re.compile(r"^(?:https?|ftp)://[^\s/?#]+(?:[/?#]\S*)?$", re.IGNORECASE)
_LABEL = re.compile(r"^[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9_])?$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}")
_CTRL = re.compile(r"[\x00-\x1f\x7f]")
# C1, bidi (sobrescritura, aislamiento y marcas), anchura cero, BOM y separadores de línea:
# disfrazan un nombre al pintarlo («report\u202efdp.exe» se ve «reportexe.pdf»).
# Escaneo de F6b-2, F3 y F5.
_HIDDEN = re.compile(r"[\x80-\x9f\u061c\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff\u2028\u2029]")


class SourceError(Exception):
    """Error de la fuente que se muestra tal cual en el panel de salida (sin la clave)."""


def cap(ctx: Any) -> int:
    """Máximo de entidades de un resultado: el límite del usuario, y nunca más de 50."""
    return max(0, min(int(ctx.limit), MAX_ENTITIES))


def require_key(ctx: Any, source: str) -> str:
    key = str(ctx.api_key or "").strip()  # una clave en blanco es como no tenerla
    if not key:
        raise SourceError(f"falta la clave de {source}: añádela en los ajustes de credenciales")
    return key


def origin(url: str) -> str:
    """`scheme://host[:puerto]` de una URL: sin credenciales, ruta ni consulta."""
    parts = urlsplit(url)
    try:
        port = f":{parts.port}" if parts.port else ""
    except ValueError:
        port = ""
    host = parts.hostname or ""
    return f"{parts.scheme}://{'[' + host + ']' if ':' in host else host}{port}"


def _host(url: str) -> str:
    return origin(url).split("://", 1)[-1] or "la fuente"


def _positive(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return min(number, MAX_WAIT) if number > 0 else None


def retry_after(resp: Any) -> float | None:
    raw = str(resp.headers.get("retry-after", "")).strip().removesuffix("s")
    return _positive(raw)


async def request(
    ctx: Any,
    method: str,
    url: str,
    *,
    source: str,
    label: str,
    headers: dict[str, str],
    params: dict[str, str] | None = None,
    form: dict[str, str] | None = None,
    json_body: dict[str, Any] | None = None,
    raw_url: str | None = None,
    missing_ok: bool = False,
) -> dict[str, Any] | None:
    """Una petición con clave. Devuelve el objeto JSON, o `None` con 404 y `missing_ok`.

    `label` es el nombre de la fuente para los mensajes («abuse.ch»). 401/403 dicen «clave
    rechazada»; 429 es `QuotaExhausted`. Nunca se repite el cuerpo de la fuente en un error.
    """
    if method == "POST":
        resp = await ctx.http.post(url, data=form, json=json_body, headers=headers)
    else:
        resp = await ctx.http.get(url, params=params, headers=headers)
    # `raw_url` sin la clave: la respuesta no repite nunca la URL con el parámetro secreto.
    ctx.raw(resp.content, raw_url or url)
    code = resp.status_code
    if code == 429:
        raise QuotaExhausted(f"{PACKAGE}.{source}", retry_after(resp))
    if code in (401, 403):
        raise SourceError(f"clave de {label} rechazada")
    if missing_ok and code == 404:
        return None
    if code != 200:
        raise SourceError(f"{_host(url)} respondió {code}")
    try:
        data = json.loads(resp.content)
    except (ValueError, RecursionError):
        raise SourceError(f"{label} no devolvió JSON válido") from None
    if not isinstance(data, dict):  # todas las API de este paquete responden con un objeto
        raise SourceError(f"{label} devolvió una respuesta inesperada")
    return data


def dict_rows(value: Any) -> list[dict[str, Any]]:
    """Los elementos que son objetos de una lista; cualquier otra cosa es una lista vacía."""
    return [r for r in value if isinstance(r, dict)] if isinstance(value, list) else []


def text(value: Any, limit: int = MAX_TEXT) -> str | None:
    """Texto recortado y sin caracteres de control; `None` si no es texto o queda vacío."""
    if not isinstance(value, str):
        return None
    clean = _HIDDEN.sub("", _CTRL.sub(" ", value)).strip()[:limit]
    return clean or None


def text_list(value: Any, *, items: int = 10, limit: int = 64) -> list[str]:
    """Lista de textos cortos, sin repetidos y recortada."""
    if not isinstance(value, list):
        return []
    out: list[str] = []
    for v in value:
        t = text(v, limit)
        if t and t not in out:
            out.append(t)
        if len(out) >= items:
            break
    return out


def number(value: Any, low: int = 0, high: int = 10**9) -> int | None:
    """Entero dentro de un rango; un booleano o un texto no valen."""
    if isinstance(value, bool):
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, int) and low <= value <= high:
        return value
    return None


def day(value: Any) -> str | None:
    """`AAAA-MM-DD` de una fecha ISO en texto; `None` si no tiene esa forma."""
    m = _DATE.match(value) if isinstance(value, str) else None
    return m.group(0) if m else None


def iso_utc(value: Any) -> str | None:
    """Fecha y hora ISO 8601 (UTC) de una marca Unix en segundos."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    try:
        return datetime.fromtimestamp(value, UTC).isoformat()
    except (OverflowError, OSError, ValueError):
        return None


def compact(props: dict[str, Any]) -> dict[str, Any]:
    """Quita los valores ausentes para no pisar propiedades existentes con vacíos."""
    return {k: v for k, v in props.items() if v is not None and v != "" and v != []}


def dedupe(items: list[Any], key: Any = None) -> list[Any]:
    seen: set[Any] = set()
    out = []
    for it in items:
        k = key(it) if key else it
        if k not in seen:
            seen.add(k)
            out.append(it)
    return out


def _clean(value: str, what: str) -> str:
    """Sin espacios alrededor; un salto de línea u otro carácter de control no se acepta."""
    if not isinstance(value, str) or _CTRL.search(value):
        raise SourceError(f"{value!r} no es {what}")
    return value.strip()


def dns_name(value: str, what: str = "un nombre DNS") -> str:
    """Nombre DNS válido en minúsculas, sin punto final y en punycode; `SourceError` si no lo es."""
    raw = _clean(value, what).rstrip(".").lower()
    try:
        name = raw if raw.isascii() else raw.encode("idna").decode("ascii")
    except UnicodeError:
        raise SourceError(f"{value!r} no es {what}") from None
    if not name or len(name) > 253 or not all(_LABEL.fullmatch(x) for x in name.split(".")):
        raise SourceError(f"{value!r} no es {what}")
    return name


def ip_text(value: str) -> str:
    """IP normalizada; `SourceError` si no es una IP (o lleva identificador de ámbito)."""
    try:
        ip = ipaddress.ip_address(_clean(value, "una IP"))
    except ValueError:
        raise SourceError(f"{value!r} no es una IP") from None
    if getattr(ip, "scope_id", None):
        raise SourceError(f"{value!r} no es una IP (lleva identificador de ámbito)")
    return str(ip)


def url_text(value: str) -> str:
    """URL http, https o ftp sin espacios ni caracteres de control; `SourceError` si no lo es."""
    what = "una URL http, https o ftp válida"
    url = _clean(value, what)
    if len(url) > 2048 or not _URL.match(url):
        raise SourceError(f"{value!r} no es {what}")
    parts = urlsplit(url)
    if "@" in parts.netloc:  # usuario y contraseña de la URL: nunca se envían a la fuente
        url = parts._replace(netloc=parts.netloc.rsplit("@", 1)[1]).geturl()
    return url


def is_url(value: Any) -> bool:
    if not isinstance(value, str) or len(value) > 2048:
        return False
    if _CTRL.search(value) or _HIDDEN.search(value):
        return False
    return bool(_URL.fullmatch(value))


def hash_text(value: str) -> tuple[str, str]:
    """`(hash en minúsculas, algoritmo)`; `SourceError` si no es MD5, SHA-1 o SHA-256."""
    h = _clean(value, "un hash MD5, SHA-1 o SHA-256").lower()
    algo = HEX_LENGTHS.get(len(h))
    if algo is None or not _HEX.match(h):
        raise SourceError(f"{value!r} no es un hash MD5, SHA-1 o SHA-256")
    return h, algo


def ip_type(value: str) -> str:
    return "rastro.IPv6Address" if ":" in value else "rastro.IPv4Address"


def classify(entity: Any) -> tuple[str, str]:
    """`(clase, valor normalizado)` de una entidad de entrada: domain, ip, url o hash."""
    tid = str(entity.type_id)
    if tid in ("rastro.Domain", "rastro.DNSName"):
        return "domain", dns_name(entity.value, "un dominio")
    if tid in IP_TYPES:
        return "ip", ip_text(entity.value)
    if tid == "rastro.URL":
        return "url", url_text(entity.value)
    if tid in HASH_TYPES:
        return "hash", hash_text(entity.value)[0]
    raise SourceError(f"el tipo {tid} no se puede consultar aquí")
