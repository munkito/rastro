"""Puntuación, puertos y etiquetas de una IP según Criminal IP (clave del usuario, una petición).

Cabecera `x-api-key` (sin verificar). `GET /v1/ip/data?ip=…&full=true`. La forma de la respuesta
y los términos de licencia no están verificados: se leen solo los campos esperados y se ignora el
resto.
"""

from typing import Any

from rastro_sdk import transform

from ._common import (
    MAX_OUT,
    as_dict,
    call,
    ip_target,
    name,
    require_key,
    rows,
    service_entities,
    text,
)
from ._meta import IP_INPUT, common

URL = "https://api.criminalip.io/v1/ip/data"
DISCLAIMER = (
    "Criminal IP: licencia y cuota sin verificar (se tratan como licencia restringida) y la "
    "cabecera de autenticación se ha tomado de su documentación sin probarla en real."
)
LEVELS = {"safe", "low", "moderate", "dangerous", "critical"}
TAG_RE = "is_"


def _level(value: Any) -> str | None:
    level = text(value, 20)
    return level.lower() if level and level.lower() in LEVELS else None


@transform(
    id="exposure.criminalip.ip",
    input=IP_INPUT,
    outputs=["rastro.Port", "rastro.Service", "rastro.IPv4Address", "rastro.IPv6Address"],
    display_name="Riesgo y puertos de la IP (Criminal IP)",
    description=(
        "Puntuación de riesgo (entrante y saliente), etiquetas (VPN, Tor, proxy, escáner…) y "
        "puertos abiertos de la IP según Criminal IP. Sin verificar contra la API real."
    ),
    **common("Criminal IP", "criminalip", "1/s", DISCLAIMER),
)
async def ip(entity: Any, ctx: Any) -> list[Any]:
    addr = ip_target(entity)
    data = await call(
        ctx,
        "GET",
        URL,
        source="criminalip",
        label="Criminal IP",
        params={"ip": addr, "full": "true"},
        headers={"x-api-key": require_key(ctx, "Criminal IP"), "Accept": "application/json"},
    )
    if data is None:
        ctx.log("info", f"Criminal IP no tiene información de {addr}")
        return []
    score = as_dict(data.get("score"))
    tags = sorted(
        k[len(TAG_RE) :]
        for k, v in as_dict(data.get("issues")).items()
        if isinstance(k, str) and k.startswith(TAG_RE) and v is True and len(k) <= 30
    )[:20]
    props: dict[str, Any] = {}
    if inbound := _level(score.get("inbound")):
        props["criminalip_inbound"] = inbound
    if outbound := _level(score.get("outbound")):
        props["criminalip_outbound"] = outbound
    if tags:
        props["criminalip_tags"] = tags
    found = []
    for p in rows(as_dict(data.get("port")).get("data"), 200):
        proto = text(p.get("socket") or p.get("protocol"), 10)
        found.append(
            {
                "port": p.get("open_port_no") or p.get("port"),
                "proto": proto.lower() if proto and proto.lower() in {"tcp", "udp"} else "tcp",
                "product": name(p.get("app_name")),
                "version": text(p.get("app_version"), 40),
            }
        )
    out = []
    if props:
        out.append(ctx.entity(entity.type_id, entity.value, properties=props))
    out += service_entities(ctx, found)
    return out[: max(0, min(int(ctx.limit), MAX_OUT))]
