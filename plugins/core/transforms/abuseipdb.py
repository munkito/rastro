"""Reputación de abuso de una IP según la API v2 de AbuseIPDB (clave gratuita del usuario).

Cuenta gratuita: 1.000 comprobaciones al día (docs/fuentes.md). Enriquece la propia IP de entrada.
"""

import ipaddress
from typing import Any

from rastro_sdk import transform

from ._common import SourceError
from ._keyed import compact, keyed_get, require_key

URL = "https://api.abuseipdb.com/api/v2/check"
SRC = "AbuseIPDB"
MAX_AGE_DAYS = "90"
ERRORS = {
    401: "clave de AbuseIPDB rechazada",
    403: "clave de AbuseIPDB rechazada",
    422: "AbuseIPDB rechazó los parámetros de la consulta (IP no válida o no pública)",
    429: "cuota diaria de AbuseIPDB agotada (1.000 comprobaciones al día); reintenta mañana",
}


@transform(
    id="core.abuseipdb.ip",
    active=False,
    input=["rastro.IPv4Address", "rastro.IPv6Address"],
    outputs=["rastro.IPv4Address", "rastro.IPv6Address"],
    version="1.0.0",
    source=SRC,
    display_name="Reputación de abuso de la IP (AbuseIPDB)",
    description="Puntuación de abuso, informes de los últimos 90 días, ISP y tipo de uso de la IP.",
    rate_limit="1/s",
    cache_ttl=86400,
    personal_data=False,
    requires_api_key="abuseipdb",
)
async def abuseipdb_ip(entity: Any, ctx: Any) -> list[Any]:
    try:
        ip = ipaddress.ip_address(entity.value.strip())
    except ValueError:
        raise SourceError(f"{entity.value!r} no es una IP") from None
    body = await keyed_get(
        ctx,
        URL,
        source=SRC,
        headers={"Key": require_key(ctx, SRC), "Accept": "application/json"},
        params={"ipAddress": str(ip), "maxAgeInDays": MAX_AGE_DAYS},
        errors=ERRORS,
    )
    data = (body or {}).get("data")
    if not isinstance(data, dict):
        raise SourceError("AbuseIPDB devolvió una respuesta inesperada")
    props = {
        "abuse_confidence_score": data.get("abuseConfidenceScore"),
        "abuse_total_reports": data.get("totalReports"),
        "abuse_distinct_users": data.get("numDistinctUsers"),
        "abuse_last_reported": data.get("lastReportedAt"),
        "usage_type": data.get("usageType"),
        "isp": data.get("isp"),
        "domain": data.get("domain"),
        "country_code": data.get("countryCode"),
        "is_tor": data.get("isTor"),
        "is_whitelisted": data.get("isWhitelisted"),
    }
    return [ctx.entity(entity.type_id, entity.value, properties=compact(props))]
