"""Servicios de una IP o un dominio según FOFA (clave del usuario, una petición).

`GET /api/v1/search/all` con `key` (y `email` si la credencial se guarda como `email:clave`).
FOFA responde 200 con `error: true` ante fallos: el texto de error de la fuente no se repite
(puede contener la clave). Ni `key` ni `email` salen en `ctx.raw`.
"""

import base64
from typing import Any

from rastro_sdk import transform
from rastro_sdk.errors import QuotaExhausted

from ._common import (
    MAX_OUT,
    SourceError,
    call,
    host_target,
    name,
    require_key,
    service_entities,
)
from ._meta import common

URL = "https://fofa.info/api/v1/search/all"
DISCLAIMER = (
    "FOFA: gratis solo para uso no comercial; las consultas gastan F-coins/cuota de la cuenta."
)
FIELDS = "ip,port,protocol,domain"
_REJECT = ("401", "unauthorized", "invalid", "[-700]", "[-3]")
_QUOTA = ("[820", "limit", "exceed", "balance", "quota")


def _credentials(ctx: Any) -> dict[str, str]:
    raw = require_key(ctx, "FOFA")
    if ":" in raw:
        email, key = raw.split(":", 1)
        return {"email": email.strip(), "key": key.strip()}
    return {"key": raw}


@transform(
    id="exposure_cn.fofa.host",
    input=["rastro.IPv4Address", "rastro.IPv6Address", "rastro.Domain"],
    outputs=["rastro.Port", "rastro.Service"],
    display_name="Servicios de la IP o dominio (FOFA)",
    description=(
        "Puertos y servicios de una IP o un dominio según FOFA, proveedor bajo jurisdicción "
        "china (hasta 50). Formato de la credencial: la clave sola, o `email:clave`."
    ),
    **common("FOFA", "fofa", "1/s", DISCLAIMER),
)
async def host(entity: Any, ctx: Any) -> list[Any]:
    target = host_target(entity)
    field = "domain" if entity.type_id == "rastro.Domain" else "ip"
    query = base64.b64encode(f'{field}="{target}"'.encode()).decode()
    creds = _credentials(ctx)
    data = await call(
        ctx,
        "GET",
        URL,
        source="fofa",
        label="FOFA",
        params={**creds, "qbase64": query, "fields": FIELDS, "size": str(MAX_OUT), "page": "1"},
        secret=("key", "email"),
    )
    if data is None:
        return []
    if data.get("error") is True:
        msg = str(data.get("errmsg") or "").lower()
        if any(t in msg for t in _REJECT):
            raise SourceError("clave de FOFA rechazada o sin permiso")
        if any(t in msg for t in _QUOTA):
            raise QuotaExhausted("exposure_cn.fofa", None)
        raise SourceError("FOFA devolvió un error")
    results = data.get("results")
    found = []
    for row in results[:200] if isinstance(results, list) else []:
        if not isinstance(row, list) or len(row) < 3:
            continue
        found.append({"port": row[1], "proto": "tcp", "product": name(row[2])})
    return service_entities(ctx, found)[: max(0, min(int(ctx.limit), MAX_OUT))]
