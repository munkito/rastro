"""Reputación de hashes, dominios, IP y URL según la API v3 de VirusTotal (clave del usuario).

La clave pública es gratuita pero limitada (4 peticiones/min, 500/día) y solo para uso no
comercial (docs/fuentes.md). Cada transform hace una única petición y enriquece la propia entidad
de entrada: un resultado con el mismo tipo y valor se fusiona con ella.
"""

import base64
import ipaddress
import re
from typing import Any
from urllib.parse import quote, urlsplit

from rastro_sdk import transform

from ._common import SourceError, clean_name, dedupe
from ._keyed import compact, iso, keyed_get, require_key

BASE = "https://www.virustotal.com/api/v3"
SRC = "VirusTotal"
DISCLAIMER = (
    "La API pública de VirusTotal es gratuita pero solo para uso no comercial y personal: no "
    "puede formar parte de productos ni servicios comerciales. Está limitada a 4 peticiones por "
    "minuto y 500 al día, y cada consulta puede quedar registrada en su conjunto de datos."
)
COMMON: dict[str, Any] = {
    "version": "1.0.0",
    "active": False,
    "source": SRC,
    "rate_limit": "4/m",
    "cache_ttl": 86400,
    "personal_data": False,
    "requires_api_key": "virustotal",
    "disclaimer": DISCLAIMER,
    "transform_set": "core.virustotal",
}
ERRORS = {
    401: "clave de VirusTotal rechazada",
    403: "clave de VirusTotal rechazada",
    429: "cuota de VirusTotal agotada (4 peticiones por minuto, 500 al día); espera y reintenta",
}
HEX_LEN = {32, 40, 64}
HASH_RE = re.compile(r"^[0-9a-f]+$")


async def _attributes(ctx: Any, path: str, what: str) -> dict[str, Any] | None:
    """Atributos del objeto de VirusTotal, o `None` si no lo conoce."""
    data = await keyed_get(
        ctx,
        f"{BASE}/{path}",
        source=SRC,
        headers={"x-apikey": require_key(ctx, SRC), "Accept": "application/json"},
        errors=ERRORS,
        missing_ok=True,
    )
    if data is None:
        ctx.log("info", f"VirusTotal no conoce {what}")
        return None
    inner = data.get("data")
    attrs = inner.get("attributes") if isinstance(inner, dict) else None
    return attrs if isinstance(attrs, dict) else {}


def _common_props(attrs: dict[str, Any]) -> dict[str, Any]:
    stats = attrs.get("last_analysis_stats")
    stats = stats if isinstance(stats, dict) else {}
    return {
        "vt_malicious": stats.get("malicious"),
        "vt_suspicious": stats.get("suspicious"),
        "vt_harmless": stats.get("harmless"),
        "vt_undetected": stats.get("undetected"),
        "vt_reputation": attrs.get("reputation"),
        "vt_last_analysis": iso(attrs.get("last_analysis_date")),
    }


@transform(
    id="core.virustotal.hash",
    input=["rastro.Hash", "rastro.MD5Hash", "rastro.SHA1Hash", "rastro.SHA256Hash"],
    outputs=["rastro.Hash", "rastro.MD5Hash", "rastro.SHA1Hash", "rastro.SHA256Hash"],
    display_name="Reputación del hash (VirusTotal)",
    description="Detecciones, reputación y tipo de fichero de un hash MD5, SHA-1 o SHA-256.",
    **COMMON,
)
async def vt_hash(entity: Any, ctx: Any) -> list[Any]:
    value = entity.value.strip().lower()
    if len(value) not in HEX_LEN or not HASH_RE.match(value):
        raise SourceError(f"{entity.value!r} no es un hash MD5, SHA-1 o SHA-256")
    attrs = await _attributes(ctx, f"files/{value}", f"el hash {value}")
    if attrs is None:
        return []
    props = _common_props(attrs) | {
        "vt_type_description": attrs.get("type_description"),
        "vt_meaningful_name": attrs.get("meaningful_name"),
        "vt_size": attrs.get("size"),
    }
    return [ctx.entity(entity.type_id, entity.value, properties=compact(props))]


@transform(
    id="core.virustotal.domain",
    input="rastro.Domain",
    outputs=["rastro.Domain", "rastro.IPv4Address", "rastro.IPv6Address"],
    display_name="Reputación del dominio (VirusTotal)",
    description="Detecciones, reputación, registrador y últimas resoluciones DNS del dominio.",
    **COMMON,
)
async def vt_domain(entity: Any, ctx: Any) -> list[Any]:
    domain = clean_name(entity.value)
    if not domain or "/" in domain:
        raise SourceError(f"{entity.value!r} no es un dominio")
    attrs = await _attributes(ctx, f"domains/{quote(domain, safe='')}", f"el dominio {domain}")
    if attrs is None:
        return []
    props = _common_props(attrs) | {
        "vt_registrar": attrs.get("registrar"),
        "vt_creation_date": iso(attrs.get("creation_date")),
    }
    out = [ctx.entity(entity.type_id, entity.value, properties=compact(props))]
    kinds = {"A": "rastro.IPv4Address", "AAAA": "rastro.IPv6Address"}
    seen: list[tuple[str, str]] = []
    for rec in attrs.get("last_dns_records") or []:
        if not isinstance(rec, dict) or rec.get("type") not in kinds:
            continue
        try:
            ip = ipaddress.ip_address(str(rec.get("value", "")).strip())
        except ValueError:
            continue
        seen.append((kinds[str(rec["type"])], str(ip)))
    out += [ctx.entity(t, ip, link_label="resuelve (VT)") for t, ip in dedupe(sorted(seen))]
    return out[: ctx.limit]


@transform(
    id="core.virustotal.ip",
    input=["rastro.IPv4Address", "rastro.IPv6Address"],
    outputs=["rastro.IPv4Address", "rastro.IPv6Address", "rastro.AS"],
    display_name="Reputación de la IP (VirusTotal)",
    description="Detecciones, reputación, propietario del AS y país de la IP.",
    **COMMON,
)
async def vt_ip(entity: Any, ctx: Any) -> list[Any]:
    try:
        ip = ipaddress.ip_address(entity.value.strip())
    except ValueError:
        raise SourceError(f"{entity.value!r} no es una IP") from None
    attrs = await _attributes(ctx, f"ip_addresses/{ip}", f"la IP {ip}")
    if attrs is None:
        return []
    asn = attrs.get("asn")
    props = _common_props(attrs) | {
        "vt_as_owner": attrs.get("as_owner"),
        "vt_asn": asn,
        "vt_country": attrs.get("country"),
    }
    out = [ctx.entity(entity.type_id, entity.value, properties=compact(props))]
    if isinstance(asn, int) and not isinstance(asn, bool) and asn > 0:
        owner = attrs.get("as_owner")
        out.append(
            ctx.entity(
                "rastro.AS",
                f"AS{asn}",
                link_label="AS (VT)",
                properties=compact({"holder": owner if isinstance(owner, str) else None}),
            )
        )
    return out[: ctx.limit]


def url_id(url: str) -> str:
    """Identificador de URL de VirusTotal: base64 url-safe sin relleno."""
    return base64.urlsafe_b64encode(url.encode()).decode().rstrip("=")


@transform(
    id="core.virustotal.url",
    input="rastro.URL",
    outputs=["rastro.URL"],
    display_name="Reputación de la URL (VirusTotal)",
    description="Detecciones y reputación de una URL ya analizada por VirusTotal.",
    **COMMON,
)
async def vt_url(entity: Any, ctx: Any) -> list[Any]:
    url = entity.value.strip()
    if not url:
        raise SourceError("la URL está vacía")
    parts = urlsplit(url)
    if "@" in parts.netloc:  # usuario y contraseña de la URL: nunca se envían a VirusTotal
        url = parts._replace(netloc=parts.netloc.rsplit("@", 1)[1]).geturl()
    attrs = await _attributes(ctx, f"urls/{url_id(url)}", "la URL")
    if attrs is None:
        return []
    return [ctx.entity(entity.type_id, entity.value, properties=compact(_common_props(attrs)))]
