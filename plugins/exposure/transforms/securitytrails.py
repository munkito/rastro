"""Subdominios e historial DNS de un dominio según SecurityTrails (clave del usuario).

Cabecera `APIKEY`. Una petición por transform. El cupo gratuito no está verificado: una consulta
rechazada por falta de cupo (403/429) se avisa sin repetir el cuerpo de la fuente.
"""

import ipaddress
from typing import Any
from urllib.parse import quote

from rastro_sdk import transform

from ._common import MAX_OUT, call, day, dns_name, require_key, rows, text
from ._meta import common

BASE = "https://api.securitytrails.com/v1"
DISCLAIMER = (
    "SecurityTrails: el cupo gratuito mensual no está verificado y las consultas cuentan contra "
    "él; la licencia del plan gratuito no está verificada."
)
_LABEL_OK = "abcdefghijklmnopqrstuvwxyz0123456789_-"


def _headers(ctx: Any) -> dict[str, str]:
    return {"APIKEY": require_key(ctx, "SecurityTrails"), "Accept": "application/json"}


@transform(
    id="exposure.securitytrails.subdomains",
    input="rastro.Domain",
    outputs=["rastro.DNSName"],
    display_name="Subdominios del dominio (SecurityTrails)",
    description="Subdominios conocidos del dominio según SecurityTrails (hasta 50).",
    **common("SecurityTrails", "securitytrails", "1/s", DISCLAIMER),
)
async def subdomains(entity: Any, ctx: Any) -> list[Any]:
    domain = dns_name(entity.value)
    data = await call(
        ctx,
        "GET",
        f"{BASE}/domain/{quote(domain, safe='')}/subdomains",
        source="securitytrails",
        label="SecurityTrails",
        params={"children_only": "false", "include_inactive": "false"},
        headers=_headers(ctx),
    )
    if data is None:
        ctx.log("info", f"SecurityTrails no conoce {domain}")
        return []
    names = data.get("subdomains")
    out: list[Any] = []
    seen: set[str] = set()
    for sub in names[:1000] if isinstance(names, list) else []:
        label = sub.strip().lower() if isinstance(sub, str) else ""
        if not label or any(c not in _LABEL_OK + "." for c in label) or label in seen:
            continue
        seen.add(label)
        out.append(ctx.entity("rastro.DNSName", f"{label}.{domain}", link_label="subdominio"))
        if len(out) >= min(ctx.limit, MAX_OUT):
            break
    return out


@transform(
    id="exposure.securitytrails.dns_history",
    input="rastro.Domain",
    outputs=["rastro.IPv4Address"],
    display_name="Historial de IP del dominio (SecurityTrails)",
    description=(
        "Direcciones IPv4 (registros A) que ha tenido el dominio, con la primera y última vez "
        "que se vieron en la etiqueta del enlace (hasta 50)."
    ),
    **common("SecurityTrails", "securitytrails", "1/s", DISCLAIMER),
)
async def dns_history(entity: Any, ctx: Any) -> list[Any]:
    domain = dns_name(entity.value)
    data = await call(
        ctx,
        "GET",
        f"{BASE}/history/{quote(domain, safe='')}/dns/a",
        source="securitytrails",
        label="SecurityTrails",
        headers=_headers(ctx),
    )
    if data is None:
        ctx.log("info", f"SecurityTrails no tiene historial de {domain}")
        return []
    found: dict[str, str] = {}
    for rec in rows(data.get("records"), 200):
        first, last = day(rec.get("first_seen")), day(rec.get("last_seen"))
        values = rec.get("values")
        for val in rows(values, 100):
            raw = text(val.get("ip"), 45)
            try:
                ip = str(ipaddress.IPv4Address(raw or ""))
            except ValueError:
                continue
            found.setdefault(ip, f"A {first or '?'} → {last or '?'}")
    return [
        ctx.entity("rastro.IPv4Address", ip, link_label=lbl)
        for ip, lbl in sorted(found.items())[: max(0, min(int(ctx.limit), MAX_OUT))]
    ]
