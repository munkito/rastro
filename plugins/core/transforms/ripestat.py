"""Sistema autónomo y prefijos anunciados según la Data API de RIPEstat.

Condiciones (docs/fuentes.md): `sourceapp` en cada llamada, solo HTTPS, como mucho 8 peticiones a
la vez y comprobar `data_call_status` (una llamada puede quedar obsoleta).
"""

import ipaddress
import re
from typing import Any

from rastro_sdk import transform

from ._common import SourceError, dedupe, get_json

BASE = "https://stat.ripe.net/data/{call}/data.json"
COMMON: dict[str, Any] = {
    "version": "1.0.0",
    "source": "RIPEstat Data API",
    "rate_limit": "4/s",
    "transform_set": "core.ripestat",
}
ASN_RE = re.compile(r"^(?:AS)?([0-9]{1,10})$", re.IGNORECASE)


async def call(ctx: Any, name: str, resource: str) -> dict[str, Any]:
    data = await get_json(
        ctx, BASE.format(call=name), params={"resource": resource, "sourceapp": "rastro"}
    )
    if not isinstance(data, dict) or data.get("status") != "ok":
        raise SourceError(f"RIPEstat {name}: {(data or {}).get('messages') or 'error'}")
    status = str(data.get("data_call_status", ""))
    if not status.startswith("supported"):
        ctx.log("warning", f"RIPEstat {name}: llamada {status or 'sin estado'}")
    inner = data.get("data")
    return inner if isinstance(inner, dict) else {}


@transform(
    id="core.ripestat.ip_to_as",
    active=False,
    input=["rastro.IPv4Address", "rastro.IPv6Address"],
    outputs=["rastro.AS", "rastro.Netblock"],
    display_name="Sistema autónomo de la IP",
    description="AS que anuncia la IP, con su titular, y el prefijo anunciado.",
    **COMMON,
)
async def ip_to_as(entity: Any, ctx: Any) -> list[Any]:
    try:
        ip = ipaddress.ip_address(entity.value.strip())
    except ValueError:
        raise SourceError(f"{entity.value!r} no es una IP") from None
    info = await call(ctx, "network-info", str(ip))
    out = []
    for asn in dedupe([str(a) for a in info.get("asns") or [] if str(a).isdigit()]):
        holder = ""
        overview = await call(ctx, "as-overview", f"AS{asn}")
        holder = str(overview.get("holder", ""))
        out.append(
            ctx.entity(
                "rastro.AS",
                f"AS{asn}",
                link_label="anunciada por",
                properties={"name": holder} if holder else None,
            )
        )
    prefix = str(info.get("prefix", ""))
    if prefix:
        out.append(ctx.entity("rastro.Netblock", prefix, link_label="prefijo"))
    return out[: ctx.limit]


@transform(
    id="core.ripestat.as_to_netblocks",
    active=False,
    input="rastro.AS",
    outputs=["rastro.Netblock"],
    display_name="Prefijos anunciados por el AS",
    description="Bloques de red que anuncia el sistema autónomo.",
    **COMMON,
)
async def as_to_netblocks(entity: Any, ctx: Any) -> list[Any]:
    m = ASN_RE.match(entity.value.strip())
    if not m:
        raise SourceError(f"{entity.value!r} no es un número de AS")
    data = await call(ctx, "announced-prefixes", f"AS{m.group(1)}")
    prefixes = dedupe(
        [
            str(p.get("prefix"))
            for p in data.get("prefixes") or []
            if isinstance(p, dict) and p.get("prefix")
        ]
    )
    if len(prefixes) > ctx.limit:
        ctx.log("info", f"{len(prefixes)} prefijos; se muestran {ctx.limit}")
    return [ctx.entity("rastro.Netblock", p, link_label="anuncia") for p in prefixes[: ctx.limit]]
