"""Utilidades compartidas por los transforms del paquete `exposure`.

Toda petición va por `ctx.http` (cliente común con protección SSRF, límite de ritmo y
reintentos) y su respuesta se registra con `ctx.raw()` con una URL **sin** la clave. La clave
solo viaja en una cabecera o en un parámetro que nunca se escribe en `raw`, mensajes de error,
registros ni propiedades. Un 429 de la fuente se convierte en `QuotaExhausted` (`source_quota`).
Un paquete no importa a otro: `exposure_cn` lleva una copia adaptada de este módulo.
"""

import ipaddress
import json
import re
from typing import Any
from urllib.parse import urlencode, urlsplit

from rastro_sdk.errors import QuotaExhausted

PACKAGE = "exposure"
MAX_WAIT = 86400.0
MAX_OUT = 50
PORT_TYPE = "rastro.Port"
SERVICE_TYPE = "rastro.Service"
_CTRL = re.compile(r"[\x00-\x1f\x7f-\x9f]+")
# bidi, anchura cero, BOM y separadores de línea: disfrazan un texto al pintarlo (escaneo de F6b-2)
_HIDDEN = re.compile(r"[\u061c\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff\u2028\u2029]")
_NAME = re.compile(r"[^A-Za-z0-9._+ /:@-]")
_LABEL = re.compile(r"^[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9_])?$")
_CVE = re.compile(r"^CVE-[0-9]{4}-[0-9]{4,}$")


class SourceError(Exception):
    """Error de la fuente que se muestra tal cual en el panel de salida."""


def require_key(ctx: Any, source: str) -> str:
    key = str(ctx.api_key or "").strip()  # una clave en blanco es como no tenerla
    if not key:
        raise SourceError(f"falta la clave de {source}: añádela en los ajustes de credenciales")
    return key


def _host(url: str) -> str:
    return urlsplit(url).hostname or "la fuente"


def public_url(url: str, params: dict[str, str] | None = None, secret: tuple[str, ...] = ()) -> str:
    """URL para `ctx.raw`: sin credenciales y sin los parámetros secretos."""
    shown = {k: v for k, v in (params or {}).items() if k not in secret}
    parts = urlsplit(url)
    base = f"{parts.scheme}://{parts.hostname or ''}{parts.path}"
    return f"{base}?{urlencode(shown)}" if shown else base


def _positive(value: Any) -> float | None:
    try:
        number = float(str(value).strip().removesuffix("s"))
    except ValueError:
        return None
    return min(number, MAX_WAIT) if number > 0 else None


def retry_after(resp: Any) -> float | None:
    return _positive(resp.headers.get("retry-after", ""))


async def call(
    ctx: Any,
    method: str,
    url: str,
    *,
    source: str,
    label: str,
    params: dict[str, str] | None = None,
    headers: dict[str, str] | None = None,
    body: dict[str, Any] | None = None,
    secret: tuple[str, ...] = (),
    missing_ok: bool = True,
    quota_codes: tuple[int, ...] = (429,),
    rejected: tuple[int, ...] = (401, 403),
) -> Any:
    """Una petición; devuelve el JSON (objeto), o `None` si hay 404 y `missing_ok`.

    `label` es el nombre de la fuente para los mensajes. 401/403 → clave rechazada;
    cuota → `QuotaExhausted`; el cuerpo de error de la fuente nunca se repite.
    """
    if method == "POST":
        resp = await ctx.http.post(url, params=params, headers=headers, json=body)
    else:
        resp = await ctx.http.get(url, params=params, headers=headers)
    ctx.raw(resp.content, public_url(url, params, secret))
    code = resp.status_code
    if code in quota_codes:
        raise QuotaExhausted(f"{PACKAGE}.{source}", retry_after(resp))
    if code in rejected:
        raise SourceError(f"clave de {label} rechazada o sin permiso")
    if missing_ok and code == 404:
        return None
    if code != 200:
        raise SourceError(f"{_host(url)} respondió {code}")
    try:
        data = json.loads(resp.content)
    except (ValueError, RecursionError):
        raise SourceError(f"{label} no devolvió JSON válido") from None
    if not isinstance(data, dict):
        raise SourceError(f"{label} devolvió una respuesta inesperada")
    return data


def as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def rows(value: Any, cap: int = 500) -> list[dict[str, Any]]:
    """Los objetos de una lista (nada más), con tope: la fuente es un tercero."""
    if not isinstance(value, list):
        return []
    return [r for r in value[:cap] if isinstance(r, dict)]


def text(value: Any, limit: int = 80) -> str | None:
    """Texto de una sola línea, sin caracteres de control, recortado."""
    if not isinstance(value, str):
        return None
    cleaned = _CTRL.sub(" ", _HIDDEN.sub("", value)).strip()[:limit]
    return cleaned or None


def name(value: Any, limit: int = 80) -> str | None:
    """Nombre de producto o servicio: solo caracteres inocuos."""
    raw = text(value, limit)
    cleaned = _NAME.sub("", raw).strip() if raw else ""
    return cleaned or None


def day(value: Any) -> str | None:
    m = re.match(r"^\d{4}-\d{2}-\d{2}", value) if isinstance(value, str) else None
    return m.group(0) if m else None


def port_number(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        number = int(str(value).strip()) if not isinstance(value, float) else int(value)
    except ValueError:
        return None
    return number if 0 < number < 65536 else None


_IP_CHARS = re.compile(r"[0-9A-Fa-f:.]{2,45}")


def ip_target(entity: Any) -> str:
    text_ = str(entity.value).strip(" ")
    # sin zona («%eth0»), saltos de línea ni otros caracteres: solo la dirección
    if not _IP_CHARS.fullmatch(text_):
        raise SourceError(f"{entity.value!r} no es una dirección IP")
    try:
        return str(ipaddress.ip_address(text_))
    except ValueError:
        raise SourceError(f"{entity.value!r} no es una dirección IP") from None


def dns_name(value: str, what: str = "un dominio") -> str:
    """Nombre DNS válido en minúsculas y punycode; `SourceError` si no lo es."""
    text_ = value.strip().rstrip(".").lower()
    try:
        ascii_name = text_ if text_.isascii() else text_.encode("idna").decode("ascii")
    except UnicodeError:
        raise SourceError(f"{value!r} no es {what}") from None
    labels = ascii_name.split(".")
    if not ascii_name or len(ascii_name) > 253 or not all(_LABEL.fullmatch(x) for x in labels):
        raise SourceError(f"{value!r} no es {what}")
    return ascii_name


def host_target(entity: Any) -> str:
    """IP o dominio de la entidad de entrada, ya validado."""
    if entity.type_id == "rastro.Domain":
        return dns_name(entity.value)
    return ip_target(entity)


def cve_id(value: Any) -> str | None:
    cve = value.strip().upper() if isinstance(value, str) else ""
    return cve if _CVE.fullmatch(cve) else None


def service_entities(
    ctx: Any, found: list[dict[str, Any]], *, label: str = "expuesto"
) -> list[Any]:
    """Port (y Service) por puerto distinto; `found`: port, proto, product, version, banner, cpe."""
    ports: dict[tuple[int, str], dict[str, Any]] = {}
    for item in found:
        number = port_number(item.get("port"))
        if number is None:
            continue
        proto = item.get("proto")
        key = (number, proto if proto in {"tcp", "udp"} else "tcp")
        slot = ports.setdefault(key, {})
        for k in ("service", "product", "version", "banner", "cpe"):
            if item.get(k) and not slot.get(k):
                slot[k] = item[k]
    out: list[Any] = []
    services: dict[str, Any] = {}
    for (number, proto), info in sorted(ports.items()):
        props: dict[str, Any] = {"number": number, "protocol": proto}
        svc = info.get("service") or info.get("product")
        if svc:
            props["service"] = str(svc).lower()
        for k in ("banner", "cpe"):
            if info.get(k):
                props[k] = info[k]
        out.append(ctx.entity(PORT_TYPE, str(number), link_label=label, properties=props))
        product = info.get("product")
        if product:
            sprops: dict[str, Any] = {"name": str(product).lower(), "port": number}
            if info.get("version"):
                sprops["version"] = info["version"]
            services.setdefault(
                f"{product}".lower(),
                ctx.entity(SERVICE_TYPE, str(product).lower(), link_label=label, properties=sprops),
            )
    return out + list(services.values())
