"""IP → sistema autónomo y AS → nombre según el mapeo IP-ASN de Team Cymru, por DNS (TXT).

Se pide DNS sobre HTTPS (no el WHOIS masivo) para pasar por el cliente común. El país es el del
registro RIR, no una geolocalización (docs/fuentes.md).
"""

import ipaddress
import re
from typing import Any

from rastro_sdk import transform

from ._common import SourceError, dedupe
from ._doh import SETTINGS, query, unquote_txt

ORIGIN4 = "origin.asn.cymru.com"
ORIGIN6 = "origin6.asn.cymru.com"
ASN_NAME = "asn.cymru.com"
COMMON: dict[str, Any] = {
    "version": "1.0.0",
    "active": False,
    "source": "Team Cymru IP-ASN (DNS)",
    "source_id": "cymru",
    "settings": SETTINGS,
    "rate_limit": "20/s",
    "transform_set": "infra.cymru",
}
MAX_ASN = 4294967295
ASN_RE = re.compile(r"^(?:AS)?([0-9]{1,10})$", re.IGNORECASE)
CC_RE = re.compile(r"^[A-Za-z]{2}$")
DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})?$")


def _bad(kind: str, txt: str) -> SourceError:
    return SourceError(f"Team Cymru devolvió un TXT mal formado ({kind}): {txt[:80]!r}")


def parse_origin(txt: str) -> dict[str, Any]:
    """`15169 | 8.8.8.0/24 | US | arpa | 1992-12-01` (varios AS separados por espacios)."""
    parts = [p.strip() for p in unquote_txt(txt).split("|")]
    if len(parts) < 5:
        raise _bad("origen", txt)
    asns = parts[0].split()
    if not asns or not all(a.isdigit() and len(a) <= 10 for a in asns):
        raise _bad("origen", txt)
    try:
        prefix = str(ipaddress.ip_network(parts[1], strict=False))
    except ValueError:
        raise _bad("origen", txt) from None
    if not CC_RE.fullmatch(parts[2]) and parts[2]:
        raise _bad("origen", txt)
    if not DATE_RE.fullmatch(parts[4]):
        raise _bad("origen", txt)
    return {
        "asns": asns,
        "prefix": prefix,
        "country": parts[2].upper(),
        "registry": parts[3].lower(),
        "allocated": parts[4],
    }


def parse_asn(txt: str) -> dict[str, str]:
    """`15169 | US | arin | 2000-03-30 | GOOGLE, US` → nombre, país, registro y fecha."""
    parts = [p.strip() for p in unquote_txt(txt).split("|", 4)]
    if len(parts) < 5 or not parts[0].isdigit() or not DATE_RE.fullmatch(parts[3]):
        raise _bad("AS", txt)
    if parts[1] and not CC_RE.fullmatch(parts[1]):
        raise _bad("AS", txt)
    return {
        "name": parts[4],
        "country": parts[1].upper(),
        "registry": parts[2].lower(),
        "allocated": parts[3],
    }


def _origin_name(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> str:
    arpa = ip.reverse_pointer
    if isinstance(ip, ipaddress.IPv4Address):
        return f"{arpa.removesuffix('.in-addr.arpa')}.{ORIGIN4}"
    return f"{arpa.removesuffix('.ip6.arpa')}.{ORIGIN6}"


@transform(
    id="infra.cymru.ip_to_as",
    input=["rastro.IPv4Address", "rastro.IPv6Address"],
    outputs=["rastro.AS"],
    display_name="Sistema autónomo de la IP (Team Cymru)",
    description=(
        "AS que origina la IP según Team Cymru, con prefijo, país del registro RIR (no es "
        "geolocalización), registro y fecha de asignación."
    ),
    cache_ttl=86400,
    **COMMON,
)
async def ip_to_as(entity: Any, ctx: Any) -> list[Any]:
    try:
        ip = ipaddress.ip_address(entity.value.strip())
    except ValueError:
        raise SourceError(f"{entity.value!r} no es una IP") from None
    records = [parse_origin(t) for t in await query(ctx, _origin_name(ip), "TXT", source="cymru")]
    if not records:
        ctx.log("info", f"Team Cymru no tiene origen para {ip}")
        return []
    out = []
    for rec in records:
        props = {
            "prefix": rec["prefix"],
            "rir_country": rec["country"],
            "registry": rec["registry"],
            "allocated": rec["allocated"],
        }
        out += [
            ctx.entity(
                "rastro.AS",
                f"AS{asn}",
                link_label="originada por",
                properties={k: v for k, v in props.items() if v},
            )
            for asn in rec["asns"]
        ]
    return dedupe(out, key=lambda e: e.value)[: ctx.limit]


@transform(
    id="infra.cymru.as_info",
    input="rastro.AS",
    outputs=["rastro.AS", "rastro.Organization"],
    display_name="Nombre y país del AS (Team Cymru)",
    description="Nombre, país del registro RIR, registro y fecha de asignación del AS.",
    cache_ttl=604800,
    **COMMON,
)
async def as_info(entity: Any, ctx: Any) -> list[Any]:
    m = ASN_RE.match(entity.value.strip())
    if not m:
        raise SourceError(f"{entity.value!r} no es un número de AS")
    asn = str(int(m.group(1)))
    if int(asn) > MAX_ASN:
        raise SourceError(f"{entity.value!r} no es un número de AS")
    texts = await query(ctx, f"AS{asn}.{ASN_NAME}", "TXT", source="cymru")
    if not texts:
        ctx.log("info", f"Team Cymru no conoce AS{asn}")
        return []
    info = parse_asn(texts[0])
    # «GOOGLE, US»: el sufijo es el país de la asignación
    holder = re.sub(r",\s*[A-Za-z]{2}$", "", info["name"]).strip()
    props = {
        "as_name": info["name"],
        "country": info["country"],
        "registry": info["registry"],
        "allocated": info["allocated"],
    }
    out = [ctx.entity("rastro.AS", f"AS{asn}", properties={k: v for k, v in props.items() if v})]
    if holder:
        out.append(ctx.entity("rastro.Organization", holder, link_label="titular"))
    return out[: ctx.limit]
