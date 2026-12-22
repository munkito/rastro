"""Geocodificación con Nominatim (OpenStreetMap): dirección → coordenadas y coordenadas → dirección.

Solo bajo demanda: Nominatim no admite consultas masivas ni periódicas, así que el validador de
machines rechaza estos transforms en una programación o un trigger (`source_on_demand_only`).
Los dos son `personal_data` (una dirección postal puede identificar a una persona) y su
resultado va con la atribución de OpenStreetMap (ODbL).
"""

import re
from typing import Any

from rastro_sdk import transform

from . import _nominatim as nm
from ._nominatim import SourceError

DISCLAIMER = (
    "Las direcciones y coordenadas se envían a Nominatim (OpenStreetMap Foundation), un tercero. "
    "Su política de uso pide consultas puntuales (1 por segundo para toda la instalación), nunca "
    "masivas ni periódicas. Los datos son © colaboradores de OpenStreetMap, licencia ODbL: hay "
    "que citar la fuente. Una dirección puede ser un dato personal."
)
COMMON: dict[str, Any] = {
    "active": False,
    "version": "1.0.0",
    "source": "Nominatim (OpenStreetMap)",
    "source_id": "nominatim",
    "personal_data": True,
    "disclaimer": DISCLAIMER,
    "rate_limit": "1/s",
    "cache_ttl": 30 * 86400,  # la política de Nominatim pide guardar las respuestas
    "transform_set": "geo.nominatim",
}
COORD = re.compile(r"^\s*(-?\d{1,3}(?:\.\d+)?)\s*[,;]\s*(-?\d{1,3}(?:\.\d+)?)\s*$")
MAX_QUERY = 300


def _coord(value: Any, lo: float, hi: float) -> float | None:
    try:
        x = float(value)
    except (TypeError, ValueError):
        return None
    return round(x, 6) if lo <= x <= hi else None


def _point(item: dict[str, Any]) -> tuple[float, float] | None:
    lat, lon = _coord(item.get("lat"), -90, 90), _coord(item.get("lon"), -180, 180)
    return (lat, lon) if lat is not None and lon is not None else None


def _text(value: Any) -> str:
    return " ".join(value.split()) if isinstance(value, str) else ""


@transform(
    id="geo.nominatim.address_to_location",
    input="rastro.Address",
    outputs=["rastro.Location"],
    display_name="Dirección → coordenadas (Nominatim)",
    description="Latitud y longitud de una dirección postal según OpenStreetMap, bajo demanda.",
    **COMMON,
)
async def address_to_location(entity: Any, ctx: Any) -> list[Any]:
    query = _text(entity.value)
    if not query or len(query) > MAX_QUERY:
        raise SourceError(f"la dirección debe tener entre 1 y {MAX_QUERY} caracteres")
    params = {"q": query, "format": "jsonv2", "limit": str(max(1, min(ctx.limit, 10)))}
    data = await nm.get(ctx, "search", params)
    if not isinstance(data, list):
        raise SourceError("Nominatim devolvió un formato inesperado")
    out, seen = [], set()
    for item in data:
        point = _point(item) if isinstance(item, dict) else None
        if point is None or point in seen:
            continue
        seen.add(point)
        name = f"{point[0]}, {point[1]}"
        props = {
            "latitude": point[0],
            "longitude": point[1],
            "display_name": _text(item.get("display_name")),
        }
        out.append(ctx.entity("rastro.Location", name, link_label="ubicada en", properties=props))
    if not out:
        ctx.log("info", "Nominatim no encontró la dirección")
    return out[: ctx.limit]


def _from_entity(entity: Any) -> tuple[float, float]:
    props = getattr(entity, "properties", None) or {}
    lat, lon = _coord(props.get("latitude"), -90, 90), _coord(props.get("longitude"), -180, 180)
    if lat is None or lon is None:
        m = COORD.match(str(entity.value))
        lat, lon = (_coord(m[1], -90, 90), _coord(m[2], -180, 180)) if m else (None, None)
    if lat is None or lon is None:
        raise SourceError("la ubicación no tiene unas coordenadas válidas (latitud, longitud)")
    return lat, lon


@transform(
    id="geo.nominatim.location_to_address",
    input="rastro.Location",
    outputs=["rastro.Address"],
    display_name="Coordenadas → dirección (Nominatim)",
    description="La dirección postal más cercana a unas coordenadas según OpenStreetMap.",
    **COMMON,
)
async def location_to_address(entity: Any, ctx: Any) -> list[Any]:
    lat, lon = _from_entity(entity)
    params = {"lat": str(lat), "lon": str(lon), "format": "jsonv2", "addressdetails": "1"}
    data = await nm.get(ctx, "reverse", params)
    if not isinstance(data, dict):
        raise SourceError("Nominatim devolvió un formato inesperado")
    name = _text(data.get("display_name"))
    if data.get("error") or not name:
        ctx.log("info", "Nominatim no tiene una dirección para esas coordenadas")
        return []
    addr = data.get("address") if isinstance(data.get("address"), dict) else {}
    street = " ".join(x for x in (_text(addr.get("road")), _text(addr.get("house_number"))) if x)
    city = next(
        (_text(addr[k]) for k in ("city", "town", "village", "municipality") if addr.get(k)), ""
    )
    props = {
        k: v
        for k, v in (
            ("street", street),
            ("city", city),
            ("postal_code", _text(addr.get("postcode"))),
        )
        if v
    }
    return [ctx.entity("rastro.Address", name, link_label="dirección", properties=props)]
