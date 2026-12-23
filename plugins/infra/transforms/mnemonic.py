"""DNS pasivo histórico de mnemonic (PassiveDNS v3), sin clave.

Sin clave solo hay datos TLP white, con 10 peticiones por minuto y 1.000 al día (docs/fuentes.md).
Un 402 trae `millisUntilResourcesAvailable`: se convierte en `source_quota`. Sin clave la
respuesta puede ser parcial (`partialResult`) y con fechas a 0: se avisa y se omiten las fechas.
"""

import ipaddress
from typing import Any
from urllib.parse import quote

from rastro_sdk import transform

from ._common import SourceError, clean_name, dns_name, get_json, ms_day, optional_key

BASE = "https://api.mnemonic.no/pdns/v3/{query}"
FETCH_LIMIT = "500"
COMMON: dict[str, Any] = {
    "version": "1.0.0",
    "active": False,
    "source": "mnemonic PassiveDNS",
    "source_id": "mnemonic",
    "optional_api_key": "mnemonic",
    "rate_limit": "10/m",
    "cache_ttl": 86400,
    "transform_set": "infra.mnemonic",
}
# registro → (tipo de entidad que sale al consultar un nombre)
NAME_RECORDS = {
    "a": "rastro.IPv4Address",
    "aaaa": "rastro.IPv6Address",
    "cname": "rastro.DNSName",
    "ns": "rastro.DNSName",
    "mx": "rastro.DNSName",
    "ptr": "rastro.DNSName",
}
IP_RECORDS = {"a", "aaaa"}


def _wait_ms(resp: Any) -> float | None:
    body = resp.json()
    meta = body.get("metaData") if isinstance(body, dict) else None
    for src in (body, meta):
        if isinstance(src, dict) and src.get("millisUntilResourcesAvailable") is not None:
            ms = float(src["millisUntilResourcesAvailable"])
            return ms / 1000 if ms > 0 else None
    return None


async def _records(ctx: Any, query: str) -> list[dict[str, Any]]:
    key_headers = optional_key(ctx, "Argus-API-Key")
    data = await get_json(
        ctx,
        BASE.format(query=quote(query, safe="")),
        source="mnemonic",
        params={"limit": FETCH_LIMIT},
        headers={"Accept": "application/json", **key_headers},
        key_name="mnemonic" if key_headers else None,
        missing_ok=True,
        quota_codes=(402, 429),
        body_hint=_wait_ms,
    )
    if not isinstance(data, dict):
        ctx.log("info", f"mnemonic no tiene datos de {query}")
        return []
    meta = data.get("metaData")
    partial = data.get("partialResult") or (isinstance(meta, dict) and meta.get("partialResult"))
    if partial:
        why = "" if key_headers else " (sin clave)"
        ctx.log("warning", f"mnemonic dio un resultado parcial{why}; faltan fechas y datos")
    rows = data.get("data")
    return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []


def _merge(rows: list[tuple[str, str, str, str | None, str | None]]) -> list[tuple[Any, ...]]:
    """Une las filas del mismo (tipo de entidad, valor, registro): primera y última vez vistas."""
    merged: dict[tuple[str, str, str], list[str | None]] = {}
    for etype, value, rtype, first, last in rows:
        cur = merged.setdefault((etype, value, rtype), [None, None])
        if first and (cur[0] is None or first < cur[0]):
            cur[0] = first
        if last and (cur[1] is None or last > cur[1]):
            cur[1] = last
    out = [(k, v[0], v[1]) for k, v in merged.items()]
    return sorted(out, key=lambda r: (r[2] or "", r[0][1]), reverse=True)


def _label(rtype: str, first: str | None, last: str | None) -> str:
    seen = f"{first or '?'} → {last or '?'}" if first or last else "fechas desconocidas"
    return f"{rtype.upper()} · {seen}"


def _results(ctx: Any, rows: list[tuple[str, str, str, str | None, str | None]]) -> list[Any]:
    merged = _merge(rows)
    out = [
        ctx.entity(etype, value, link_label=_label(rtype, first, last))
        for (etype, value, rtype), first, last in merged
    ]
    if len(out) > ctx.limit:
        ctx.log("info", f"{len(out)} resultados; se muestran {ctx.limit}")
    return out[: ctx.limit]


@transform(
    id="infra.mnemonic.dns_history",
    input="rastro.DNSName",
    outputs=["rastro.IPv4Address", "rastro.IPv6Address", "rastro.DNSName"],
    display_name="Historial DNS (mnemonic)",
    description=(
        "A qué IP y nombres ha apuntado el nombre, con primera y última vez vistos y el tipo de "
        "registro. Sin clave: 10 consultas por minuto, 1.000 al día y datos TLP white."
    ),
    **COMMON,
)
async def dns_history(entity: Any, ctx: Any) -> list[Any]:
    name = dns_name(entity.value)
    rows = []
    for rec in await _records(ctx, name):
        rtype = str(rec.get("rrtype", "")).lower()
        answer = str(rec.get("answer", "")).strip()
        etype = NAME_RECORDS.get(rtype)
        if etype is None or not answer:
            continue
        if rtype in IP_RECORDS:
            try:
                answer = str(ipaddress.ip_address(answer))
            except ValueError:
                continue
        else:
            answer = clean_name(answer.split()[-1])
            if not answer:
                continue
        rows.append(
            (
                etype,
                answer,
                rtype,
                ms_day(rec.get("firstSeenTimestamp")),
                ms_day(rec.get("lastSeenTimestamp")),
            )
        )
    return _results(ctx, rows)


@transform(
    id="infra.mnemonic.ip_history",
    input=["rastro.IPv4Address", "rastro.IPv6Address"],
    outputs=["rastro.DNSName"],
    display_name="Nombres que apuntaron a la IP (mnemonic)",
    description=(
        "Nombres que han resuelto a la IP, con primera y última vez vistos. Sin clave: 10 "
        "consultas por minuto, 1.000 al día y datos TLP white."
    ),
    **COMMON,
)
async def ip_history(entity: Any, ctx: Any) -> list[Any]:
    try:
        ip = ipaddress.ip_address(entity.value.strip())
    except ValueError:
        raise SourceError(f"{entity.value!r} no es una IP") from None
    if getattr(ip, "scope_id", None):
        raise SourceError(f"{entity.value!r} no es una IP (lleva identificador de ámbito)")
    rows = []
    for rec in await _records(ctx, str(ip)):
        rtype = str(rec.get("rrtype", "")).lower()
        host = clean_name(str(rec.get("query", "")))
        if rtype not in IP_RECORDS or not host:
            continue
        rows.append(
            (
                "rastro.DNSName",
                host,
                rtype,
                ms_day(rec.get("firstSeenTimestamp")),
                ms_day(rec.get("lastSeenTimestamp")),
            )
        )
    return _results(ctx, rows)
