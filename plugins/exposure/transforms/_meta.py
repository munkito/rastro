"""Metadatos comunes de los transforms de `exposure` (aviso de paquete y de fuente)."""

from typing import Any

PKG_NOTE = (
    "Consulta la exposición de servicios de terceros: la IP o el dominio de la investigación "
    "sale al proveedor, que puede registrarla. Las licencias del plan gratuito suelen ser solo "
    "no comerciales y las cuotas son de pago."
)
IP_INPUT = ["rastro.IPv4Address", "rastro.IPv6Address"]


def common(
    source: str, source_id: str, rate: str, disclaimer: str, ttl: int = 86400
) -> dict[str, Any]:
    return {
        "version": "1.0.0",
        "active": False,
        "source": source,
        "source_id": source_id,
        "rate_limit": rate,
        "cache_ttl": ttl,
        "personal_data": False,
        "requires_api_key": source_id,
        "disclaimer": f"{disclaimer} {PKG_NOTE}",
        "transform_set": f"exposure.{source_id}",
    }
