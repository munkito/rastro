"""IP → país, continente y AS según IPinfo Lite (clave gratuita del usuario, sin límite).

El token va en el parámetro `token` de la URL: a `ctx.raw` se le pasa la URL **sin** él y los
errores de la fuente se sustituyen por textos propios. Datos con licencia CC BY-SA 4.0: la
atribución de la fuente viaja en cada procedencia. Solo se consultan IP públicas.
"""

import ipaddress
import json
import re
from typing import Any

import httpx

from rastro_sdk import transform
from rastro_sdk.errors import QuotaExhausted

BASE = "https://api.ipinfo.io/lite"
SOURCE = "geo.ipinfo"
MAX_BYTES = 256 * 1024
ASN_RE = re.compile(r"^AS[0-9]{1,10}$")
CC_RE = re.compile(r"^[A-Z]{2}$")
DISCLAIMER = (
    "IPinfo Lite es gratuito con tu clave y sus datos van con licencia CC BY-SA 4.0: hay que "
    "atribuir a IPinfo.io. La IP consultada sale a IPinfo y puede quedar registrada allí."
)


class SourceError(Exception):
    """Error de la fuente que se muestra tal cual en el panel de salida."""


def _text(value: Any, limit: int = 120) -> str | None:
    return value.strip()[:limit] if isinstance(value, str) and value.strip() else None


def _clean(props: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in props.items() if v is not None}


@transform(
    id="geo.ipinfo.ip",
    active=False,
    input=["rastro.IPv4Address", "rastro.IPv6Address"],
    outputs=["rastro.IPv4Address", "rastro.IPv6Address", "rastro.Country", "rastro.AS"],
    version="1.0.0",
    source="IPinfo Lite",
    source_id="ipinfo",
    requires_api_key="ipinfo",
    display_name="País y AS de la IP (IPinfo Lite)",
    description=(
        "País, continente y sistema autónomo (con su nombre y dominio) de una IP pública según "
        "IPinfo Lite. Necesita la clave gratuita de IPinfo; datos CC BY-SA 4.0 con atribución."
    ),
    rate_limit="5/s",
    cache_ttl=86400,
    disclaimer=DISCLAIMER,
    transform_set="geo.ipinfo",
)
async def ipinfo_ip(entity: Any, ctx: Any) -> list[Any]:
    try:
        raw = str(entity.value).strip(" ")
        if not re.fullmatch(r"[0-9A-Fa-f:.]{2,45}", raw):  # sin zona ni saltos de línea
            raise ValueError(raw)
        ip = ipaddress.ip_address(raw)
    except ValueError:
        raise SourceError(f"{entity.value!r} no es una IP") from None
    if not ip.is_global:
        raise SourceError(f"{ip} no es una IP pública: IPinfo no la geolocaliza")
    token = str(ctx.api_key or "").strip()  # una clave en blanco es como no tenerla
    if not token:
        raise SourceError("falta la clave de IPinfo: añádela en los ajustes de credenciales")
    url = f"{BASE}/{ip}"
    try:
        resp = await ctx.http.get(url, params={"token": str(token)})
    except httpx.HTTPError:
        raise SourceError("no se pudo contactar con IPinfo") from None
    ctx.raw(resp.content, url)
    code = resp.status_code
    if code == 429:
        raise QuotaExhausted(SOURCE, None)
    if code in (401, 403):
        raise SourceError("clave de IPinfo rechazada")
    if code == 404:
        ctx.log("info", f"IPinfo no tiene datos de {ip}")
        return []
    if code != 200:
        raise SourceError(f"IPinfo respondió {code}")
    if len(resp.content) > MAX_BYTES:
        raise SourceError("IPinfo devolvió una respuesta demasiado grande")
    try:
        data = json.loads(resp.content)
    except (ValueError, RecursionError):
        raise SourceError("IPinfo no devolvió JSON válido") from None
    if not isinstance(data, dict):
        raise SourceError("IPinfo devolvió una respuesta inesperada")
    cc = _text(data.get("country_code"), 2)
    cc = cc.upper() if cc and CC_RE.match(cc.upper()) else None
    country = _text(data.get("country"))
    props = _clean(
        {
            "country_code": cc,
            "country": country,
            "continent": _text(data.get("continent")),
            "continent_code": _text(data.get("continent_code"), 2),
        }
    )
    out = [ctx.entity(entity.type_id, entity.value, properties=props)]
    if country:
        out.append(
            ctx.entity(
                "rastro.Country",
                country,
                link_label="ubicada en",
                properties=_clean({"iso_code": cc}),
            )
        )
    asn = _text(data.get("asn"), 12)
    if asn and ASN_RE.match(asn.upper()):
        out.append(
            ctx.entity(
                "rastro.AS",
                asn.upper(),
                link_label="AS (IPinfo)",
                properties=_clean(
                    {"name": _text(data.get("as_name")), "domain": _text(data.get("as_domain"))}
                ),
            )
        )
    return out[: ctx.limit]
