"""ThreatFox (abuse.ch): indicadores de compromiso (IOC) y la familia de malware asociada.

Una única petición POST de búsqueda: `search_ioc` para dominio, IP o URL y `search_hash` para
un hash. Nunca se envía un IOC a ThreatFox. Necesita la clave `Auth-Key` de auth.abuse.ch.
"""

from typing import Any

from rastro_sdk import transform

from ._abusech import COMMON, call, status_of
from ._common import (
    HASH_TYPES,
    IP_TYPES,
    cap,
    classify,
    compact,
    dedupe,
    dict_rows,
    number,
    text,
    text_list,
)

API = "https://threatfox-api.abuse.ch/api/v1/"


def _aliases(value: Any) -> list[str]:
    if not isinstance(value, str):
        return []
    return text_list([a.strip() for a in value.split(",")], items=10, limit=64)


@transform(
    id="threatintel.threatfox.ioc",
    input=["rastro.Domain", "rastro.URL", *IP_TYPES, *HASH_TYPES],
    outputs=["rastro.Indicator", "rastro.Malware"],
    display_name="IOC y malware asociado (ThreatFox)",
    description=(
        "Indicadores de compromiso que ThreatFox relaciona con un dominio, IP, URL o hash, con "
        "su tipo, confianza y la familia de malware. Una petición; necesita la clave de abuse.ch "
        "(solo sin ánimo de lucro)."
    ),
    transform_set="threatintel.threatfox",
    **COMMON,
)
async def threatfox_ioc(entity: Any, ctx: Any) -> list[Any]:
    kind, value = classify(entity)
    if kind == "hash":
        body: dict[str, Any] = {"query": "search_hash", "hash": value}
    else:
        body = {"query": "search_ioc", "search_term": value, "exact_match": True}
    data = await call(ctx, API, json_body=body)
    if status_of(data) != "ok":
        ctx.log("info", f"ThreatFox no conoce {value[:80]}")
        return []
    out: list[Any] = []
    malware: list[Any] = []
    for row in dedupe(dict_rows(data.get("data")), key=lambda r: str(r.get("ioc"))):
        ioc = text(row.get("ioc"), 512)
        if ioc is None:
            continue
        props = compact(
            {
                "value": ioc,
                "kind": text(row.get("ioc_type"), 64),
                "confidence": number(row.get("confidence_level"), 0, 100),
                "threat_type": text(row.get("threat_type"), 64),
                "first_seen": text(row.get("first_seen"), 32),
                "last_seen": text(row.get("last_seen"), 32),
                "tags": text_list(row.get("tags")),
            }
        )
        out.append(
            ctx.entity("rastro.Indicator", ioc, link_label="IOC (ThreatFox)", properties=props)
        )
        name = text(row.get("malware_printable"), 128)
        if name and name.lower() != "unknown malware":
            malware.append(
                ctx.entity(
                    "rastro.Malware",
                    name,
                    link_label="familia (ThreatFox)",
                    properties=compact(
                        {
                            "name": name,
                            "family": text(row.get("malware"), 128),
                            "aliases": _aliases(row.get("malware_alias")),
                        }
                    ),
                )
            )
    out += dedupe(malware, key=lambda e: e.value.lower())
    if len(out) > cap(ctx):
        ctx.log("info", f"{len(out)} resultados; se muestran {cap(ctx)}")
    return out[: cap(ctx)]
