"""AlienVault OTX (LevelBlue): pulsos que citan un indicador y su DNS pasivo.

Cada transform hace una única petición GET con la clave en la cabecera `X-OTX-API-KEY`. El EULA
de OTX es no comercial y sin redistribución.
"""

import ipaddress
from typing import Any
from urllib.parse import quote

from rastro_sdk import transform

from ._common import (
    HASH_TYPES,
    IP_TYPES,
    SourceError,
    cap,
    classify,
    compact,
    day,
    dedupe,
    dict_rows,
    dns_name,
    number,
    request,
    require_key,
    text,
    text_list,
)

SOURCE = "otx"
LABEL = "AlienVault OTX"
BASE = "https://otx.alienvault.com/api/v1/indicators"
DISCLAIMER = (
    "AlienVault OTX (LevelBlue) se rige por un EULA no comercial y sin redistribución: sus datos "
    "no pueden formar parte de productos ni servicios comerciales. Cada consulta sale a OTX con "
    "tu clave y puede quedar registrada. Eres responsable de cumplir sus términos."
)
COMMON: dict[str, Any] = {
    "version": "1.0.0",
    "active": False,
    "source": LABEL,
    "source_id": SOURCE,
    "rate_limit": "5/s",
    "cache_ttl": 86400,
    "personal_data": False,
    "requires_api_key": SOURCE,
    "disclaimer": DISCLAIMER,
}
RECORD_TYPES = {
    "a": "rastro.IPv4Address",
    "aaaa": "rastro.IPv6Address",
    "cname": "rastro.DNSName",
    "ns": "rastro.DNSName",
    "mx": "rastro.DNSName",
}


async def _get(ctx: Any, kind: str, value: str, section: str) -> dict[str, Any] | None:
    # El valor va en la ruta: se codifica entero (una URL lleva `/`, `?` y `#`).
    return await request(
        ctx,
        "GET",
        f"{BASE}/{kind}/{quote(value, safe='')}/{section}",
        source=SOURCE,
        label=LABEL,
        headers={"X-OTX-API-KEY": require_key(ctx, LABEL), "Accept": "application/json"},
        missing_ok=True,
    )


def _otx_type(klass: str, value: str) -> str:
    if klass == "ip":
        return "IPv6" if ":" in value else "IPv4"
    return {"domain": "domain", "url": "url", "hash": "file"}[klass]


@transform(
    id="threatintel.otx.indicator",
    input=["rastro.Domain", "rastro.URL", *IP_TYPES, *HASH_TYPES],
    outputs=["rastro.Campaign", "rastro.Domain", "rastro.URL", *IP_TYPES, *HASH_TYPES],
    display_name="Pulsos y reputación (AlienVault OTX)",
    description=(
        "Pulsos de OTX que citan el dominio, IP, URL o hash (como campañas) y su reputación, país "
        "y número de pulsos. Una petición; necesita la clave de OTX (EULA no comercial)."
    ),
    transform_set="threatintel.otx",
    **COMMON,
)
async def otx_indicator(entity: Any, ctx: Any) -> list[Any]:
    klass, value = classify(entity)
    data = await _get(ctx, _otx_type(klass, value), value, "general")
    if data is None:
        ctx.log("info", "OTX no conoce el indicador")
        return []
    info = data.get("pulse_info")
    info = info if isinstance(info, dict) else {}
    validation = [
        v.get("name") or v.get("message")
        for v in dict_rows(data.get("validation"))
        if isinstance(v.get("name") or v.get("message"), str)
    ]
    props = compact(
        {
            "otx_pulse_count": number(info.get("count")),
            "otx_reputation": number(data.get("reputation"), -(10**6), 10**6),
            "otx_country": text(data.get("country_name"), 64),
            "otx_asn": text(data.get("asn"), 128),
            "otx_validation": text_list(validation),
        }
    )
    out: list[Any] = [ctx.entity(entity.type_id, entity.value, properties=props)] if props else []
    pulses = dedupe(
        [p for p in dict_rows(info.get("pulses")) if text(p.get("name"), 255)],
        key=lambda p: str(text(p.get("name"), 255)).lower(),
    )
    for p in pulses:
        name = str(text(p.get("name"), 255))
        out.append(
            ctx.entity(
                "rastro.Campaign",
                name,
                link_label="pulso OTX",
                properties=compact(
                    {
                        "name": name,
                        "start_date": day(p.get("created")),
                        "otx_tags": text_list(p.get("tags")),
                        "otx_adversary": text(p.get("adversary"), 128),
                    }
                ),
            )
        )
    if len(out) > cap(ctx):
        ctx.log("info", f"{len(out)} resultados; se muestran {cap(ctx)}")
    return out[: cap(ctx)]


def _label(rtype: str, first: str | None, last: str | None) -> str:
    seen = f"{first or '?'} → {last or '?'}" if first or last else "fechas desconocidas"
    return f"{rtype.upper()} · {seen}"


def _address(rtype: str, answer: str) -> tuple[str, str] | None:
    etype = RECORD_TYPES.get(rtype)
    if etype is None:
        return None
    try:
        if etype == "rastro.DNSName":
            return etype, dns_name(answer.split()[-1])
        return etype, str(ipaddress.ip_address(answer.strip()))
    except (ValueError, SourceError, IndexError):
        return None


@transform(
    id="threatintel.otx.passive_dns",
    input=["rastro.Domain", *IP_TYPES],
    outputs=[*IP_TYPES, "rastro.DNSName"],
    display_name="DNS pasivo (AlienVault OTX)",
    description=(
        "IP y nombres que el dominio ha resuelto, o nombres que han apuntado a la IP, con "
        "primera y última vez vistos. Una petición; necesita la clave de OTX (EULA no comercial)."
    ),
    transform_set="threatintel.otx",
    **COMMON,
)
async def otx_passive_dns(entity: Any, ctx: Any) -> list[Any]:
    klass, value = classify(entity)
    if klass not in ("domain", "ip"):
        raise SourceError("el DNS pasivo de OTX necesita un dominio o una IP")
    data = await _get(ctx, _otx_type(klass, value), value, "passive_dns")
    if data is None:
        ctx.log("info", "OTX no tiene DNS pasivo de ese indicador")
        return []
    merged: dict[tuple[str, str, str], list[str | None]] = {}
    for rec in dict_rows(data.get("passive_dns")):
        rtype = str(rec.get("record_type", "")).lower()
        found: tuple[str, str] | None
        if klass == "ip":
            if rtype not in ("a", "aaaa"):
                continue
            try:
                found = ("rastro.DNSName", dns_name(str(rec.get("hostname", ""))))
            except SourceError:
                continue
        else:
            found = _address(rtype, str(rec.get("address", "")))
        if found is None or found[1] == value:
            continue
        first, last = day(rec.get("first")), day(rec.get("last"))
        cur = merged.setdefault((found[0], found[1], rtype), [None, None])
        if first and (cur[0] is None or first < cur[0]):
            cur[0] = first
        if last and (cur[1] is None or last > cur[1]):
            cur[1] = last
    rows = sorted(merged.items(), key=lambda kv: (kv[1][1] or "", kv[0][1]), reverse=True)
    out = [
        ctx.entity(etype, val, link_label=_label(rtype, first, last))
        for (etype, val, rtype), (first, last) in rows
    ]
    if len(out) > cap(ctx):
        ctx.log("info", f"{len(out)} resultados; se muestran {cap(ctx)}")
    return out[: cap(ctx)]
