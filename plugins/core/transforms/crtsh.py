"""Subdominios a partir de los registros de transparencia de certificados de crt.sh.

crt.sh es inestable (docs/fuentes.md): timeout largo, reintentos del cliente común y caché de una
semana, porque los certificados emitidos cambian poco.
"""

from datetime import datetime
from typing import Any

from rastro_sdk import transform

from ._common import clean_name, get_json

URL = "https://crt.sh/"


@transform(
    id="core.crtsh.domain_to_subdomains",
    active=False,
    input="rastro.Domain",
    outputs=["rastro.DNSName"],
    version="1.1.0",
    source="crt.sh (Sectigo)",
    display_name="Subdominios por certificados",
    description="Nombres que aparecen en certificados emitidos para el dominio.",
    timeout=60,
    cache_ttl=7 * 86400,
    rate_limit="1/s",
    settings={"include_expired": {"type": "boolean", "default": True}},
)
async def domain_to_subdomains(entity: Any, ctx: Any) -> list[Any]:
    domain = clean_name(entity.value)
    params = {"q": f"%.{domain}", "output": "json"}
    if not ctx.settings.get("include_expired", True):
        params["exclude"] = "expired"
    rows = await get_json(ctx, URL, params=params) or []
    names: dict[str, int] = {}
    seen: dict[str, list[str]] = {}  # nombre -> fechas not_before de los certificados
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        issued = _date(row.get("not_before"))
        for raw in str(row.get("name_value", "")).split("\n"):
            name = clean_name(raw).removeprefix("*.")
            if name != domain and name.endswith("." + domain) and " " not in name:
                names[name] = names.get(name, 0) + 1
                if issued:
                    seen.setdefault(name, []).append(issued)
    if len(names) > ctx.limit:
        ctx.log("info", f"{len(names)} subdominios; se muestran los {ctx.limit} más vistos")
    best = sorted(names, key=lambda n: (-names[n], n))[: ctx.limit]
    return [
        ctx.entity("rastro.DNSName", n, link_label="certificado", properties=_span(seen.get(n)))
        for n in best
    ]


def _date(value: Any) -> str | None:
    """`not_before` de crt.sh (`2024-01-05T10:00:00`) a fecha ISO `2024-01-05`; None si no vale."""
    try:
        return datetime.fromisoformat(str(value).strip()[:10]).date().isoformat()
    except ValueError:
        return None


def _span(dates: list[str] | None) -> dict[str, str]:
    return {"first_seen": min(dates), "last_seen": max(dates)} if dates else {}
