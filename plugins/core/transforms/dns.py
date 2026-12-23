"""Consultas DNS por DNS sobre HTTPS (formato JSON), con el resolvedor que elija el admin.

Por defecto, Cloudflare 1.1.1.1 (docs/fuentes.md). Usar DoH y no el resolvedor del sistema hace
que la consulta pase por el cliente común (SSRF, rate limit) y se pueda probar sin red.
"""

import ipaddress
from typing import Any

from rastro_sdk import transform

from ._common import SourceError, clean_name, dedupe, get_json, origin

RESOLVER = "https://cloudflare-dns.com/dns-query"
# `admin_only`: el resolvedor es una URL que visita el worker; solo la fija el admin.
SETTINGS = {"resolver": {"type": "string", "default": RESOLVER, "admin_only": True}}
COMMON: dict[str, Any] = {
    "version": "1.0.0",
    "source": "DNS (Cloudflare 1.1.1.1 por defecto)",
    "settings": SETTINGS,
    "rate_limit": "20/s",
    "transform_set": "core.dns",
}
TYPE_CODES = {"A": 1, "NS": 2, "CNAME": 5, "SOA": 6, "PTR": 12, "MX": 15, "TXT": 16, "AAAA": 28}
MAX_TXT_CHARS = 2_048  # lo más largo que admite el valor de una entidad del grafo
RCODES = {2: "fallo del servidor (SERVFAIL)", 5: "consulta rechazada (REFUSED)"}


async def query(ctx: Any, name: str, rtype: str) -> list[str]:
    """Los datos de las respuestas del tipo pedido. NXDOMAIN o sin respuesta: lista vacía."""
    resolver = str(ctx.settings.get("resolver") or RESOLVER)
    data = await get_json(
        ctx,
        resolver,
        params={"name": name, "type": rtype},
        headers={"Accept": "application/dns-json"},
        raw_url=origin(resolver),  # el resolvedor puede llevar credenciales o un perfil privado
    )
    status = data.get("Status", 0) if isinstance(data, dict) else -1
    if status == 3:  # NXDOMAIN
        ctx.log("info", f"{name} no existe (NXDOMAIN)")
        return []
    if status != 0:
        raise SourceError(f"DNS {rtype} de {name}: {RCODES.get(status, f'código {status}')}")
    code = TYPE_CODES[rtype]
    answers = data.get("Answer") or []
    return [
        str(a.get("data", "")) for a in answers if isinstance(a, dict) and a.get("type") == code
    ]


def _limit(ctx: Any, items: list[Any]) -> list[Any]:
    return dedupe(items)[: ctx.limit]


@transform(
    id="core.dns.domain_to_ipv4",
    active=False,
    input="rastro.DNSName",
    outputs=["rastro.IPv4Address"],
    display_name="A Direcciones IPv4",
    description="Registros A del nombre.",
    **COMMON,
)
async def domain_to_ipv4(entity: Any, ctx: Any) -> list[Any]:
    ips = [ip for ip in await query(ctx, entity.value, "A") if _is_ip(ip, 4)]
    return [ctx.entity("rastro.IPv4Address", ip, link_label="A") for ip in _limit(ctx, ips)]


@transform(
    id="core.dns.domain_to_ipv6",
    active=False,
    input="rastro.DNSName",
    outputs=["rastro.IPv6Address"],
    display_name="AAAA Direcciones IPv6",
    description="Registros AAAA del nombre.",
    **COMMON,
)
async def domain_to_ipv6(entity: Any, ctx: Any) -> list[Any]:
    ips = [
        str(ipaddress.ip_address(ip))
        for ip in await query(ctx, entity.value, "AAAA")
        if _is_ip(ip, 6)
    ]
    return [ctx.entity("rastro.IPv6Address", ip, link_label="AAAA") for ip in _limit(ctx, ips)]


@transform(
    id="core.dns.domain_to_mx",
    active=False,
    input="rastro.DNSName",
    outputs=["rastro.MXRecord"],
    display_name="MX Servidores de correo",
    description="Registros MX con su prioridad.",
    **COMMON,
)
async def domain_to_mx(entity: Any, ctx: Any) -> list[Any]:
    out = []
    for rec in await query(ctx, entity.value, "MX"):
        prio, _, host = rec.partition(" ")
        host = clean_name(host)
        if host and prio.isdigit():
            out.append((host, int(prio)))
    out = sorted(dedupe(out, key=lambda r: r[0]), key=lambda r: (r[1], r[0]))[: ctx.limit]
    return [
        ctx.entity("rastro.MXRecord", h, link_label=f"MX {p}", properties={"priority": p})
        for h, p in out
    ]


@transform(
    id="core.dns.domain_to_ns",
    active=False,
    input="rastro.DNSName",
    outputs=["rastro.NSRecord"],
    display_name="NS Servidores de nombres",
    description="Registros NS.",
    **COMMON,
)
async def domain_to_ns(entity: Any, ctx: Any) -> list[Any]:
    hosts = sorted(h for h in (clean_name(r) for r in await query(ctx, entity.value, "NS")) if h)
    return [ctx.entity("rastro.NSRecord", h, link_label="NS") for h in _limit(ctx, hosts)]


@transform(
    id="core.dns.domain_to_txt",
    active=False,
    input="rastro.DNSName",
    outputs=["rastro.Phrase"],
    display_name="TXT Registros de texto",
    description="Registros TXT (SPF, verificaciones…) y los de _dmarc (DMARC).",
    **{**COMMON, "version": "1.1.0"},
)
async def domain_to_txt(entity: Any, ctx: Any) -> list[Any]:
    texts = _texts(await query(ctx, entity.value, "TXT"))
    out = [ctx.entity("rastro.Phrase", t, link_label="TXT") for t in _limit(ctx, texts)]
    try:  # DMARC es un extra: si falla o no existe, no se pierden los TXT del dominio
        dmarc = _texts(await query(ctx, f"_dmarc.{entity.value}", "TXT"))
    except SourceError as err:
        ctx.log("info", f"sin DMARC: {err}")
        dmarc = []
    out += [ctx.entity("rastro.Phrase", t, link_label="TXT _dmarc") for t in _limit(ctx, dmarc)]
    return out[: ctx.limit]


@transform(
    id="core.dns.dnsname_to_cname",
    active=False,
    input="rastro.DNSName",
    outputs=["rastro.DNSName"],
    display_name="CNAME Alias",
    description="A qué nombre apunta el alias.",
    **COMMON,
)
async def dnsname_to_cname(entity: Any, ctx: Any) -> list[Any]:
    hosts = [h for h in (clean_name(r) for r in await query(ctx, entity.value, "CNAME")) if h]
    return [ctx.entity("rastro.DNSName", h, link_label="CNAME") for h in _limit(ctx, hosts)]


@transform(
    id="core.dns.domain_to_soa",
    active=False,
    input="rastro.DNSName",
    outputs=["rastro.NSRecord", "rastro.Phrase"],
    display_name="SOA Autoridad de la zona",
    description="Servidor primario y datos del registro SOA.",
    **COMMON,
)
async def domain_to_soa(entity: Any, ctx: Any) -> list[Any]:
    out = []
    for rec in (await query(ctx, entity.value, "SOA"))[:1]:
        parts = rec.split()
        if len(parts) < 7:
            continue
        mname, rname = clean_name(parts[0]), clean_name(parts[1])
        out.append(ctx.entity("rastro.NSRecord", mname, link_label="SOA primario"))
        out.append(
            ctx.entity("rastro.Phrase", f"SOA {mname} {rname} serie {parts[2]}", link_label="SOA")
        )
    return out[: ctx.limit]


@transform(
    id="core.dns.ip_to_dnsname",
    active=False,
    input=["rastro.IPv4Address", "rastro.IPv6Address"],
    outputs=["rastro.DNSName"],
    display_name="PTR DNS inverso",
    description="Nombres del registro PTR de la IP.",
    **COMMON,
)
async def ip_to_dnsname(entity: Any, ctx: Any) -> list[Any]:
    try:
        arpa = ipaddress.ip_address(entity.value.strip()).reverse_pointer
    except ValueError:
        raise SourceError(f"{entity.value!r} no es una IP") from None
    hosts = [h for h in (clean_name(r) for r in await query(ctx, arpa, "PTR")) if h]
    return [ctx.entity("rastro.DNSName", h, link_label="PTR") for h in _limit(ctx, hosts)]


def _is_ip(value: str, version: int) -> bool:
    try:
        return ipaddress.ip_address(value).version == version
    except ValueError:
        return False


def _texts(records: list[str]) -> list[str]:
    """Los TXT que el grafo admite: sin los que quedan en blanco y recortados a
    `MAX_TXT_CHARS`. Los publica el dueño del dominio: uno raro no debe tumbar el resto."""
    out = []
    for raw in records:
        text = _unquote(raw)[:MAX_TXT_CHARS].strip()
        if text:
            out.append(text)
    return out


def _unquote(txt: str) -> str:
    """`"v=spf1 " "include:x"` → `v=spf1 include:x` (las cadenas de un TXT van seguidas)."""
    txt = txt.strip()
    if not txt.startswith('"'):
        return txt
    parts, buf, inside, esc = [], "", False, False
    for ch in txt:
        if esc:
            buf, esc = buf + ch, False
        elif ch == "\\" and inside:
            esc = True
        elif ch == '"':
            if inside:
                parts.append(buf)
                buf = ""
            inside = not inside
        elif inside:
            buf += ch
    return "".join(parts)
