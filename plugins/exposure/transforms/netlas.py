"""Servicios de una IP o un dominio según Netlas (clave del usuario, una petición).

`GET /api/responses/?q=ip:… | host:…` con `Authorization: Bearer`. El plan gratuito es solo para
uso personal no comercial. Se leen como mucho las primeras 20 respuestas (una página).
"""

from typing import Any

from rastro_sdk import transform

from ._common import MAX_OUT, as_dict, call, host_target, name, require_key, rows, service_entities
from ._meta import common

URL = "https://app.netlas.io/api/responses/"
DISCLAIMER = (
    "Netlas: el plan gratuito es solo para uso personal no comercial y tiene una cuota diaria "
    "de peticiones; los resultados de pago no se consultan."
)


@transform(
    id="exposure.netlas.host",
    input=["rastro.IPv4Address", "rastro.IPv6Address", "rastro.Domain"],
    outputs=["rastro.Port", "rastro.Service"],
    display_name="Servicios de la IP o dominio (Netlas)",
    description="Puertos y servicios de una IP o un dominio según Netlas (hasta 50).",
    **common("Netlas", "netlas", "1/s", DISCLAIMER),
)
async def host(entity: Any, ctx: Any) -> list[Any]:
    target = host_target(entity)
    field = "host" if entity.type_id == "rastro.Domain" else "ip"
    data = await call(
        ctx,
        "GET",
        URL,
        source="netlas",
        label="Netlas",
        params={"q": f"{field}:{target}", "start": "0"},
        headers={
            "Authorization": f"Bearer {require_key(ctx, 'Netlas')}",
            "Accept": "application/json",
        },
    )
    if data is None:
        ctx.log("info", f"Netlas no tiene información de {target}")
        return []
    found = []
    for item in rows(data.get("items"), 100):
        d = as_dict(item.get("data"))
        proto = d.get("prot4") if d.get("prot4") in {"tcp", "udp"} else "tcp"
        found.append(
            {
                "port": d.get("port"),
                "proto": proto,
                "product": name(d.get("protocol") or d.get("prot7")),
            }
        )
    return service_entities(ctx, found)[: max(0, min(int(ctx.limit), MAX_OUT))]
