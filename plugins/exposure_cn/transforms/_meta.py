"""Metadatos comunes de los transforms de `exposure_cn` (proveedores bajo jurisdicción china)."""

from typing import Any

PKG_NOTE = (
    "JURISDICCIÓN CHINA: el proveedor está sometido a las leyes de datos e inteligencia de la "
    "República Popular China; el indicador consultado y la IP del servidor quedan registrados "
    "allí. Licencia no comercial en el plan gratuito."
)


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
        "transform_set": f"exposure_cn.{source_id}",
    }
