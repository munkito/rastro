"""Servicios expuestos de una IP según Shodan (clave del usuario, una petición).

`GET /shodan/host/{ip}`: puertos, producto y versión, CPE, banner resumido y CVE. El banner se
guarda solo en su primera línea y recortado (puede traer datos sensibles). La clave va en el
parámetro `key`, que nunca se escribe en `ctx.raw`.
"""

from typing import Any

from rastro_sdk import transform

from ._common import (
    MAX_OUT,
    as_dict,
    call,
    cve_id,
    ip_target,
    name,
    require_key,
    rows,
    service_entities,
    text,
)
from ._meta import IP_INPUT, common

BASE = "https://api.shodan.io/shodan/host"
DISCLAIMER = (
    "Shodan limita a 1 petición por segundo; las consultas por IP gastan créditos de la cuenta "
    "según el plan y los términos de uso no están verificados."
)
MAX_CVES = 15


def _banner(value: Any) -> str | None:
    first = value.strip().splitlines()[0] if isinstance(value, str) and value.strip() else ""
    return text(first, 120)


def _cpe(value: Any) -> str | None:
    items = value if isinstance(value, list) else []
    first = next((c for c in items if isinstance(c, str) and c.startswith("cpe:")), None)
    return text(first, 100)


@transform(
    id="exposure.shodan.host",
    input=IP_INPUT,
    outputs=["rastro.Port", "rastro.Service", "rastro.CVE"],
    display_name="Servicios expuestos de la IP (Shodan)",
    description=(
        "Puertos y servicios de la IP según Shodan, con producto, versión, CPE, banner resumido "
        "(primera línea) y vulnerabilidades (CVE) asociadas. Hasta 50 resultados."
    ),
    **common("Shodan", "shodan", "1/s", DISCLAIMER),
)
async def host(entity: Any, ctx: Any) -> list[Any]:
    ip = ip_target(entity)
    data = await call(
        ctx,
        "GET",
        f"{BASE}/{ip}",
        source="shodan",
        label="Shodan",
        params={"key": require_key(ctx, "Shodan")},
        secret=("key",),
        quota_codes=(429,),
    )
    if data is None:
        ctx.log("info", f"Shodan no tiene información de {ip}")
        return []
    found: list[dict[str, Any]] = []
    cves: dict[str, None] = {}
    for banner in rows(data.get("data")):
        transport = banner.get("transport")
        found.append(
            {
                "port": banner.get("port"),
                "proto": transport.lower() if isinstance(transport, str) else "tcp",
                "product": name(banner.get("product")),
                "version": text(banner.get("version"), 40),
                "banner": _banner(banner.get("data")),
                "cpe": _cpe(banner.get("cpe")),
            }
        )
        for cve in as_dict(banner.get("vulns")):
            if c := cve_id(cve):
                cves.setdefault(c)
    top = data.get("vulns")
    for cve in top if isinstance(top, list) else []:
        if c := cve_id(cve):
            cves.setdefault(c)
    if not found:
        for port in data.get("ports", []) if isinstance(data.get("ports"), list) else []:
            found.append({"port": port, "proto": "tcp"})
    out = service_entities(ctx, found)
    out += [
        ctx.entity("rastro.CVE", c, link_label="vulnerable", properties={"id": c})
        for c in sorted(cves)[:MAX_CVES]
    ]
    return out[: max(0, min(int(ctx.limit), MAX_OUT))]
