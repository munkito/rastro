"""Servicios expuestos y fugas de configuración de una IP o un dominio según LeakIX, sin clave.

Anónimo da datos con 30 días de retraso y pocos resultados (docs/fuentes.md). Minimización de
datos: de cada fuga solo se guarda `{type, date}`; nunca el resumen, los datos ni credenciales.
"""

import ipaddress
import re
from typing import Any
from urllib.parse import quote

from rastro_sdk import transform

from ._common import SourceError, day, dns_name, get_json, optional_key

BASE = "https://leakix.net"
MAX_LEAKS = 50
SERVICE_RE = re.compile(r"^[a-z0-9._+-]{1,40}$", re.IGNORECASE)
LEAK_TYPE_RE = re.compile(r"[^A-Za-z0-9._ -]")
DISCLAIMER = (
    "Sin clave, LeakIX da los datos con 30 días de retraso y pocos resultados; con la clave "
    "(opcional) se usa su cupo. Solo se guarda el tipo de fuga y su fecha. Uso comercial solo "
    "con el plan Enterprise."
)
COMMON: dict[str, Any] = {
    "version": "1.0.0",
    "active": False,
    "source": "LeakIX",
    "source_id": "leakix",
    "optional_api_key": "leakix",
    "rate_limit": "1/s",
    "cache_ttl": 86400,
    "disclaimer": DISCLAIMER,
    "transform_set": "infra.leakix",
}


def _events(data: Any, key: str) -> list[dict[str, Any]]:
    rows = data.get(key) if isinstance(data, dict) else None
    return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []


def _services(ctx: Any, data: Any) -> list[Any]:
    found: dict[tuple[int, str], str] = {}
    for ev in _events(data, "Services"):
        try:
            port = int(str(ev.get("port")))
        except ValueError:
            continue
        if not 0 < port < 65536:
            continue
        transport = ev.get("transport")
        proto = str(transport[0]).lower() if isinstance(transport, list) and transport else "tcp"
        proto = proto if proto in {"tcp", "udp"} else "tcp"
        name = str(ev.get("protocol") or "")
        name = name if SERVICE_RE.fullmatch(name) else ""
        key = (port, proto)
        found[key] = found.get(key) or name
    return [
        ctx.entity(
            "rastro.Port",
            str(port),
            link_label="expuesto",
            properties={"number": port, "protocol": proto, **({"service": svc} if svc else {})},
        )
        for (port, proto), svc in sorted(found.items())
    ]


def _leaks(data: Any) -> list[dict[str, str]]:
    """Solo `{type, date}` de cada fuga: lo demás del evento no se lee."""
    seen: set[tuple[str, str]] = set()
    out = []
    for ev in _events(data, "Leaks"):
        kind = LEAK_TYPE_RE.sub("", str(ev.get("event_source") or "")).strip()[:60]
        when = day(ev.get("time"))
        if kind and when and (kind, when) not in seen:
            seen.add((kind, when))
            out.append({"type": kind, "date": when})
    return sorted(out, key=lambda x: (x["date"], x["type"]), reverse=True)[:MAX_LEAKS]


async def _lookup(ctx: Any, path: str, own_type: str, own_value: str) -> list[Any]:
    key_headers = optional_key(ctx, "api-key")
    data = await get_json(
        ctx,
        f"{BASE}/{path}",
        source="leakix",
        headers={"Accept": "application/json", **key_headers},
        missing_ok=True,
        quota_codes=(402, 429),
        key_name="LeakIX" if key_headers else None,
    )
    if not isinstance(data, dict):
        ctx.log("info", f"LeakIX no tiene datos de {own_value}")
        return []
    if not key_headers:
        ctx.log("info", "LeakIX anónimo: datos con 30 días de retraso y pocos resultados")
    out = _services(ctx, data)
    leaks = _leaks(data)
    if leaks:
        out.append(ctx.entity(own_type, own_value, properties={"leaks": leaks}))
    return out[: ctx.limit]


@transform(
    id="infra.leakix.host",
    input="rastro.IPv4Address",
    outputs=["rastro.Port", "rastro.IPv4Address"],
    display_name="Servicios y fugas de la IP (LeakIX)",
    description=(
        "Servicios expuestos (Port) y fugas de configuración de la IP; de cada fuga solo el tipo "
        "y la fecha. Sin clave: datos con 30 días de retraso y pocos resultados."
    ),
    **COMMON,
)
async def host(entity: Any, ctx: Any) -> list[Any]:
    try:
        ip = ipaddress.IPv4Address(entity.value.strip())
    except ValueError:
        raise SourceError(f"{entity.value!r} no es una IPv4") from None
    return await _lookup(ctx, f"host/{ip}", "rastro.IPv4Address", str(ip))


@transform(
    id="infra.leakix.domain",
    input="rastro.Domain",
    outputs=["rastro.Port", "rastro.Domain"],
    display_name="Servicios y fugas del dominio (LeakIX)",
    description=(
        "Servicios expuestos (Port) y fugas de configuración del dominio; de cada fuga solo el "
        "tipo y la fecha. Sin clave: datos con 30 días de retraso y pocos resultados."
    ),
    **COMMON,
)
async def domain(entity: Any, ctx: Any) -> list[Any]:
    name = dns_name(entity.value, "un dominio")
    return await _lookup(ctx, f"domain/{quote(name, safe='')}", "rastro.Domain", name)
