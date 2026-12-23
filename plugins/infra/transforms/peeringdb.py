"""Red (organización) y puntos de intercambio (IX) de un AS según PeeringDB, sin clave.

Límites estrictos (docs/fuentes.md): 20 peticiones por minuto por IP y 2 si la petición es
idéntica, así que hay caché de 7 días y un único consumidor a la vez. Los datos tienen copyright
bajo la AUP de PeeringDB: sin marketing ni publicidad ni paso en bloque a terceros.
"""

import re
from typing import Any

from rastro_sdk import transform

from ._common import SourceError, decode_json, dedupe, fetch, get_json, optional_key

BASE = "https://www.peeringdb.com/api"
MAX_ASN = 4294967295
ASN_RE = re.compile(r"^(?:AS)?([0-9]{1,10})$", re.IGNORECASE)
WAIT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*second", re.IGNORECASE)


def _wait(resp: Any) -> float | None:
    """PeeringDB dice «Expected available in 25 seconds» en el detalle del 429."""
    m = WAIT_RE.search(str(resp.text))
    return float(m.group(1)) if m else None


def _rows(data: Any) -> list[dict[str, Any]]:
    rows = data.get("data") if isinstance(data, dict) else None
    return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []


def _text(value: Any, limit: int = 200) -> str:
    return str(value).strip()[:limit] if isinstance(value, str | int) else ""


async def _org_name(ctx: Any, net: dict[str, Any]) -> str:
    org = net.get("org")
    if isinstance(org, dict) and _text(org.get("name")):
        return _text(org.get("name"))
    org_id = net.get("org_id")
    if isinstance(org_id, int) and not isinstance(org_id, bool):
        key_headers = optional_key(ctx, "Authorization", "Api-Key ")
        resp = await fetch(
            ctx,
            f"{BASE}/org/{org_id}",
            source="peeringdb",
            headers=key_headers or None,
            quota_codes=(402, 429),
            body_hint=_wait,
            key_name="PeeringDB" if key_headers else None,
        )
        if resp.status_code == 200:
            found = _rows(decode_json(resp, BASE))
            if found and _text(found[0].get("name")):
                return _text(found[0].get("name"))
    return ""


@transform(
    id="infra.peeringdb.as_network",
    active=False,
    input="rastro.AS",
    outputs=["rastro.Organization"],
    version="1.0.0",
    display_name="Organización y puntos de intercambio (PeeringDB)",
    description=(
        "Organización titular de la red del AS y los puntos de intercambio (IX) donde está "
        "presente. Sin clave: 20 consultas por minuto, de una en una y con caché de 7 días."
    ),
    source="PeeringDB",
    source_id="peeringdb",
    optional_api_key="peeringdb",
    rate_limit="20/m",
    cache_ttl=604800,
    transform_set="infra.peeringdb",
)
async def as_network(entity: Any, ctx: Any) -> list[Any]:
    m = ASN_RE.match(entity.value.strip())
    if not m:
        raise SourceError(f"{entity.value!r} no es un número de AS")
    asn = int(m.group(1))
    if asn > MAX_ASN:
        raise SourceError(f"{entity.value!r} no es un número de AS")
    key_headers = optional_key(ctx, "Authorization", "Api-Key ")
    data = await get_json(
        ctx,
        f"{BASE}/net",
        source="peeringdb",
        params={"asn": str(asn), "depth": "2"},
        headers={"Accept": "application/json", **key_headers},
        quota_codes=(402, 429),
        body_hint=_wait,
        key_name="PeeringDB" if key_headers else None,
    )
    nets = _rows(data)
    if not nets:
        ctx.log("info", f"PeeringDB no tiene la red AS{asn}")
        return []
    net = nets[0]
    out: list[Any] = []
    org = await _org_name(ctx, net) or _text(net.get("name"))
    if org:
        out.append(ctx.entity("rastro.Organization", org, link_label="titular"))
    links = net.get("netixlan_set")
    names = [
        _text(x.get("name"))
        for x in (links if isinstance(links, list) else [])
        if isinstance(x, dict)
    ]
    ixs = sorted(dedupe([n for n in names if n]), key=str.lower)
    out += [
        ctx.entity(
            "rastro.Organization", ix, link_label="presente en el IX", properties={"kind": "ix"}
        )
        for ix in ixs
    ]
    if len(out) > ctx.limit:
        ctx.log("info", f"{len(out)} resultados; se muestran {ctx.limit}")
    return out[: ctx.limit]
