"""RDAP (sucesor de WHOIS) de dominios e IP, con el bootstrap de IANA para elegir el servidor.

Los datos de contacto pueden ser personales: los dos transforms son `personal_data` y solo corren
en casos con base jurídica válida (F2-10). Cada registro tiene sus condiciones (docs/fuentes.md):
el disclaimer las resume y cada usuario lo acepta la primera vez.
"""

import ipaddress
from datetime import UTC, datetime
from typing import Any

from rastro_sdk import transform

from ._common import SourceError, clean_name, dedupe, get_json

BOOTSTRAP = "https://data.iana.org/rdap/{kind}.json"
DISCLAIMER = (
    "Los datos RDAP vienen de cada registro (ARIN, RIPE NCC, registros de dominios…) y se usan "
    "según sus términos: solo para fines técnicos, operativos o de investigación, sin "
    "republicarlos ni usarlos con fines comerciales o de marketing, y sin copiar partes "
    "significativas de sus bases de datos. Pueden contener datos personales."
)
COMMON: dict[str, Any] = {
    "version": "1.0.0",
    "source": "RDAP (bootstrap de IANA)",
    "rate_limit": "2/s",
    "personal_data": True,
    "disclaimer": DISCLAIMER,
    "transform_set": "core.rdap",
}
HIDDEN = ("redacted", "privacy", "data protected", "not disclosed", "withheld", "gdpr")


async def _server(ctx: Any, kind: str, match: Any) -> str:
    data = await get_json(ctx, BOOTSTRAP.format(kind=kind))
    best, best_len = None, -1
    for service in (data or {}).get("services", []):
        if not (isinstance(service, list) and len(service) == 2 and service[1]):
            continue
        for key in service[0]:
            size = match(str(key))
            if size is not None and size > best_len:
                best, best_len = str(service[1][0]), size
    if best is None or not best.startswith("https://"):
        raise SourceError("ningún servidor RDAP de IANA cubre este recurso")
    return best if best.endswith("/") else best + "/"


def _vcard(ent: dict[str, Any]) -> dict[str, str]:
    out: dict[str, str] = {}
    arr = ent.get("vcardArray")
    if isinstance(arr, list) and len(arr) == 2 and isinstance(arr[1], list):
        for prop in arr[1]:
            if isinstance(prop, list) and len(prop) >= 4 and isinstance(prop[3], str):
                out.setdefault(str(prop[0]), prop[3].strip())
    return out


def _visible(text: str) -> bool:
    low = text.lower()
    return bool(text) and not any(h in low for h in HIDDEN)


def _walk(entities: Any, depth: int = 0) -> list[tuple[list[str], dict[str, str]]]:
    """(roles, vCard) de cada entidad, también las anidadas (p. ej. el abuso del registrador)."""
    out: list[tuple[list[str], dict[str, str]]] = []
    if not isinstance(entities, list) or depth > 3:
        return out
    for ent in entities:
        if isinstance(ent, dict):
            roles = [str(r) for r in ent.get("roles", []) if isinstance(r, str)]
            out.append((roles, _vcard(ent)))
            out += _walk(ent.get("entities"), depth + 1)
    return out


def _contacts(ctx: Any, data: dict[str, Any], *, registrar: bool) -> list[Any]:
    out = []
    for roles, card in _walk(data.get("entities")):
        label = ", ".join(roles) or "contacto"
        name, org = card.get("fn", ""), card.get("org", "")
        if "registrar" in roles and registrar:
            if _visible(name):
                out.append(ctx.entity("rastro.Organization", name, link_label="registrador"))
        elif card.get("kind") == "individual" and _visible(name):
            out.append(ctx.entity("rastro.Person", name, link_label=label))
        elif _visible(org or name):
            out.append(ctx.entity("rastro.Organization", org or name, link_label=label))
        email = card.get("email", "")
        if "@" in email and _visible(email):
            out.append(ctx.entity("rastro.EmailAddress", email.lower(), link_label=label))
    return out


def _iso(value: Any) -> str | None:
    """Fecha RDAP (RFC 3339) a ISO 8601 en UTC; None si no se entiende."""
    try:
        when = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    return when.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _domain_props(data: dict[str, Any]) -> dict[str, str]:
    props: dict[str, str] = {}
    for ev in data.get("events") or []:
        key = {"registration": "registered_at", "expiration": "expires_at"}.get(
            str(ev.get("eventAction", "")) if isinstance(ev, dict) else ""
        )
        when = _iso(ev.get("eventDate")) if key else None
        if key and when and key not in props:
            props[key] = when
    for roles, card in _walk(data.get("entities")):
        if "registrar" in roles and _visible(card.get("fn", "")):
            props["registrar"] = card["fn"]
            break
    return props


@transform(
    id="core.rdap.domain",
    active=False,
    input="rastro.Domain",
    outputs=["rastro.Organization", "rastro.Person", "rastro.EmailAddress", "rastro.NSRecord"],
    display_name="RDAP del dominio",
    description=(
        "Registrador, titular y contactos visibles, servidores de nombres y, en el dominio, "
        "fechas de alta y vencimiento y registrador."
    ),
    **{**COMMON, "version": "1.1.0"},
)
async def rdap_domain(entity: Any, ctx: Any) -> list[Any]:
    name = clean_name(entity.value)
    tld = name.rsplit(".", 1)[-1]
    base = await _server(ctx, "dns", lambda key: len(key) if key.lower() == tld else None)
    data = await get_json(ctx, f"{base}domain/{name}", missing_ok=True)
    if data is None:
        ctx.log("info", f"{name} no está registrado en RDAP")
        return []
    out = _contacts(ctx, data, registrar=True)
    if props := _domain_props(data):
        out.insert(0, ctx.entity(entity.type_id, entity.value, properties=props))
    for ns in data.get("nameservers") or []:
        host = clean_name(str(ns.get("ldhName", ""))) if isinstance(ns, dict) else ""
        if host:
            out.append(ctx.entity("rastro.NSRecord", host, link_label="NS"))
    return dedupe(out, key=lambda e: (e.type_id, e.value.lower()))[: ctx.limit]


def _net_match(ip: Any) -> Any:
    def match(key: str) -> int | None:
        try:
            net = ipaddress.ip_network(key, strict=False)
        except ValueError:
            return None
        return net.prefixlen if net.version == ip.version and ip in net else None

    return match


def _cidrs(data: dict[str, Any]) -> list[str]:
    out = []
    for c in data.get("cidr0_cidrs") or []:
        prefix = c.get("v4prefix") or c.get("v6prefix") if isinstance(c, dict) else None
        if prefix and isinstance(c.get("length"), int):
            out.append(str(ipaddress.ip_network(f"{prefix}/{c['length']}", strict=False)))
    if not out and data.get("startAddress") and data.get("endAddress"):
        start = ipaddress.ip_address(str(data["startAddress"]))
        end = ipaddress.ip_address(str(data["endAddress"]))
        out = [str(n) for n in ipaddress.summarize_address_range(start, end)]  # type: ignore[arg-type]
    return out


@transform(
    id="core.rdap.ip",
    active=False,
    input=["rastro.IPv4Address", "rastro.IPv6Address"],
    outputs=["rastro.Netblock", "rastro.Organization", "rastro.Person", "rastro.EmailAddress"],
    display_name="RDAP de la IP",
    description="Bloque de red, titular y contacto de abuso del registro regional.",
    **COMMON,
)
async def rdap_ip(entity: Any, ctx: Any) -> list[Any]:
    try:
        ip = ipaddress.ip_address(entity.value.strip())
    except ValueError:
        raise SourceError(f"{entity.value!r} no es una IP") from None
    kind = "ipv4" if ip.version == 4 else "ipv6"
    base = await _server(ctx, kind, _net_match(ip))
    data = await get_json(ctx, f"{base}ip/{ip}", missing_ok=True)
    if data is None:
        return []
    owner = str(data.get("name", ""))
    country = str(data.get("country", ""))
    props = {k: v for k, v in (("owner", owner), ("country", country)) if v}
    out = [
        ctx.entity("rastro.Netblock", cidr, link_label="RDAP", properties={"owner": owner})
        for cidr in _cidrs(data)[:4]
    ]
    if props:
        ctx.log("info", f"red {owner or '?'} ({country or '?'})")
    out += _contacts(ctx, data, registrar=False)
    return dedupe(out, key=lambda e: (e.type_id, e.value.lower()))[: ctx.limit]
