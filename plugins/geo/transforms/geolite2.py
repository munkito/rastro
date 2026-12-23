"""IP → país, ciudad aproximada y AS con la copia local de MaxMind GeoLite2 (F6b-3 D2 y D3).

Sin red: consulta los conjuntos `geo.geolite2_city` y `geo.geolite2_asn`, que el núcleo descarga
con la clave de MaxMind del administrador y borra a los 30 días sin comprobar (EULA). La EULA
prohíbe ubicar a una persona u hogar: las coordenadas se redondean a 2 decimales (≈ 1 km) y van
con su radio de precisión. Solo IP públicas.
"""

import ipaddress
import re
from typing import Any

from rastro_sdk import transform
from rastro_sdk.datasets import DatasetAccessError, DatasetNotReady

CITY = "geo.geolite2_city"
ASN = "geo.geolite2_asn"
CC_RE = re.compile(r"^[A-Z]{2}$")
NOT_READY = (
    "GeoLite2 aún no está descargado: añade la clave de MaxMind (maxmind) en Administración → "
    "Transforms y enciende sus conjuntos en Conjuntos de datos"
)


class SourceError(Exception):
    """Error que se muestra tal cual en el panel de salida."""


def _text(value: Any, limit: int = 120) -> str | None:
    return value.strip()[:limit] if isinstance(value, str) and value.strip() else None


def _name(node: Any) -> str | None:
    names = node.get("names") if isinstance(node, dict) else None
    if not isinstance(names, dict):
        return None
    return _text(names.get("es")) or _text(names.get("en"))


def _num(value: Any, lo: float, hi: float) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return round(float(value), 2) if lo <= value <= hi else None


def _clean(props: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in props.items() if v is not None}


async def _lookup(ctx: Any, dataset_id: str, ip: str) -> tuple[bool, dict[str, Any] | None]:
    """(hay datos, registro). Un conjunto apagado o aún sin descargar no tiene datos."""
    try:
        return True, await ctx.datasets.lookup(dataset_id, ip)
    except (DatasetNotReady, DatasetAccessError):
        return False, None


@transform(
    id="geo.geolite2.ip",
    active=False,
    input=["rastro.IPv4Address", "rastro.IPv6Address"],
    outputs=["rastro.IPv4Address", "rastro.IPv6Address", "rastro.Country", "rastro.Location",
             "rastro.AS"],
    version="1.0.0",
    source="MaxMind GeoLite2",
    source_id="maxmind",
    display_name="País, ciudad aproximada y AS de la IP (GeoLite2)",
    description=(
        "País, ciudad aproximada (con su radio de precisión) y sistema autónomo de una IP "
        "pública según la copia local de MaxMind GeoLite2, sin enviar la IP a nadie. Necesita "
        "la clave gratuita de MaxMind para descargar la base."
    ),
    cache_ttl=0,
    transform_set="geo.geolite2",
    datasets=[CITY, ASN],
)  # fmt: skip
async def geolite2_ip(entity: Any, ctx: Any) -> list[Any]:
    raw = str(entity.value).strip(" ")
    try:
        if not re.fullmatch(r"[0-9A-Fa-f:.]{2,45}", raw):  # sin zona ni saltos de línea
            raise ValueError(raw)
        ip = ipaddress.ip_address(raw)
    except ValueError:
        raise SourceError(f"{entity.value!r} no es una IP") from None
    if not ip.is_global:
        raise SourceError(f"{ip} no es una IP pública: GeoLite2 no la geolocaliza")
    city_ready, city = await _lookup(ctx, CITY, str(ip))
    asn_ready, asn = await _lookup(ctx, ASN, str(ip))
    if not city_ready and not asn_ready:
        raise SourceError(NOT_READY)
    out: list[Any] = []
    props: dict[str, Any] = {}
    if city:
        country = city.get("country") if isinstance(city.get("country"), dict) else {}
        cc = _text(country.get("iso_code"), 2)
        cc = cc if cc and CC_RE.match(cc) else None
        cname = _name(country)
        props.update({"country_code": cc, "country": cname})
        if cname:
            out.append(ctx.entity("rastro.Country", cname, link_label="ubicada en (GeoLite2)",
                                  properties=_clean({"iso_code": cc})))  # fmt: skip
        loc = city.get("location") if isinstance(city.get("location"), dict) else {}
        lat, lon = _num(loc.get("latitude"), -90, 90), _num(loc.get("longitude"), -180, 180)
        town = _name(city.get("city"))
        if lat is not None and lon is not None:
            radius = loc.get("accuracy_radius")
            radius = radius if isinstance(radius, int) and 0 < radius <= 20000 else None
            out.append(ctx.entity(
                "rastro.Location", f"{town or cname or 'Ubicación'} (≈ {lat}, {lon})",
                link_label="ubicación aproximada (GeoLite2)",
                properties=_clean({"latitude": lat, "longitude": lon, "city": town,
                                   "country": cname, "accuracy_radius_km": radius}),
            ))  # fmt: skip
    if asn:
        number = asn.get("autonomous_system_number")
        if isinstance(number, int) and not isinstance(number, bool) and 0 < number < 2**32:
            org = _text(asn.get("autonomous_system_organization"))
            props["asn"] = f"AS{number}"
            out.append(ctx.entity("rastro.AS", f"AS{number}", link_label="AS (GeoLite2)",
                                  properties=_clean({"name": org})))  # fmt: skip
    if not out:
        ctx.log("info", f"GeoLite2 no tiene datos de {ip}")
        return []
    return [ctx.entity(entity.type_id, entity.value, properties=_clean(props)), *out][: ctx.limit]
