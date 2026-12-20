"""Puertos abiertos, vulnerabilidades conocidas y nombres de una IP según Shodan InternetDB.

Gratis y sin clave para uso no comercial (docs/fuentes.md). Los datos se actualizan cada semana.
"""

import ipaddress
from typing import Any

from rastro_sdk import transform

from ._common import SourceError, clean_name, get_json

URL = "https://internetdb.shodan.io/{ip}"


@transform(
    id="core.internetdb.ip",
    active=False,
    input="rastro.IPv4Address",
    outputs=["rastro.Port", "rastro.CVE", "rastro.DNSName"],
    version="1.0.0",
    source="Shodan InternetDB",
    display_name="Puertos y vulnerabilidades (InternetDB)",
    description="Puertos abiertos, CVE conocidos y nombres asociados a la IP.",
    rate_limit="1/s",
)
async def internetdb_ip(entity: Any, ctx: Any) -> list[Any]:
    try:
        ip = ipaddress.ip_address(entity.value.strip())
    except ValueError:
        raise SourceError(f"{entity.value!r} no es una IP") from None
    data = await get_json(ctx, URL.format(ip=ip), missing_ok=True)
    if not isinstance(data, dict):
        ctx.log("info", f"InternetDB no tiene datos de {ip}")
        return []
    out = [
        ctx.entity(
            "rastro.Port", str(p), link_label="abierto", properties={"number": p, "protocol": "tcp"}
        )
        for p in sorted({p for p in data.get("ports") or [] if isinstance(p, int)})
    ]
    out += [
        ctx.entity("rastro.CVE", str(v).upper(), link_label="vulnerable")
        for v in sorted({str(v) for v in data.get("vulns") or []})
    ]
    out += [
        ctx.entity("rastro.DNSName", clean_name(str(h)), link_label="nombre")
        for h in sorted({str(h) for h in data.get("hostnames") or []})
        if clean_name(str(h))
    ]
    return out[: ctx.limit]
