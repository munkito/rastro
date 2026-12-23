"""Servicios de una IP o un dominio según ZoomEye v2 (clave del usuario, una petición).

`POST /v2/search` con la cabecera `API-KEY` y la consulta en `qbase64`. Cada búsqueda gasta puntos
de la cuenta. El texto de error de la fuente no se repite.
"""

import base64
from typing import Any

from rastro_sdk import transform

from ._common import (
    MAX_OUT,
    SourceError,
    call,
    host_target,
    name,
    require_key,
    rows,
    service_entities,
)
from ._meta import common

URL = "https://api.zoomeye.ai/v2/search"
DISCLAIMER = "ZoomEye: cada búsqueda gasta puntos de la cuenta; licencia sin verificar."
OK_CODE = 60000


@transform(
    id="exposure_cn.zoomeye.host",
    input=["rastro.IPv4Address", "rastro.IPv6Address", "rastro.Domain"],
    outputs=["rastro.Port", "rastro.Service"],
    display_name="Servicios de la IP o dominio (ZoomEye)",
    description=(
        "Puertos y servicios de una IP o un dominio según ZoomEye, proveedor bajo jurisdicción "
        "china (hasta 50)."
    ),
    **common("ZoomEye", "zoomeye", "1/s", DISCLAIMER),
)
async def host(entity: Any, ctx: Any) -> list[Any]:
    target = host_target(entity)
    field = "domain" if entity.type_id == "rastro.Domain" else "ip"
    query = base64.b64encode(f'{field}="{target}"'.encode()).decode()
    data = await call(
        ctx,
        "POST",
        URL,
        source="zoomeye",
        label="ZoomEye",
        headers={"API-KEY": require_key(ctx, "ZoomEye"), "Accept": "application/json"},
        body={"qbase64": query, "page": 1, "pagesize": MAX_OUT},
    )
    if data is None:
        return []
    if data.get("code") != OK_CODE:
        raise SourceError("ZoomEye devolvió un error")
    found = [
        {"port": r.get("port"), "proto": "tcp", "product": name(r.get("service"))}
        for r in rows(data.get("data"), 200)
    ]
    return service_entities(ctx, found)[: max(0, min(int(ctx.limit), MAX_OUT))]
