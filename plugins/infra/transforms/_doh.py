"""Consultas DNS por DNS sobre HTTPS (formato JSON), con el resolvedor que elija el admin.

Copia adaptada de `core.dns` (un paquete no importa a otro). Por defecto, Cloudflare 1.1.1.1.
"""

from typing import Any

from ._common import SourceError, get_json, origin

RESOLVER = "https://cloudflare-dns.com/dns-query"
# `admin_only`: el resolvedor es una URL que visita el worker; solo la fija el admin.
SETTINGS = {"resolver": {"type": "string", "default": RESOLVER, "admin_only": True}}
TYPE_CODES = {"A": 1, "NS": 2, "CNAME": 5, "TXT": 16, "AAAA": 28}
RCODES = {2: "fallo del servidor (SERVFAIL)", 5: "consulta rechazada (REFUSED)"}


async def query(ctx: Any, name: str, rtype: str, *, source: str, record: bool = True) -> list[str]:
    """Los datos de las respuestas del tipo pedido. NXDOMAIN o sin respuesta: lista vacía."""
    resolver = str(ctx.settings.get("resolver") or RESOLVER)
    data = await get_json(
        ctx,
        resolver,
        source=source,
        params={"name": name, "type": rtype},
        headers={"Accept": "application/dns-json"},
        record=record,
        raw_url=origin(resolver),  # el resolvedor puede llevar credenciales o un perfil privado
    )
    status = data.get("Status", 0) if isinstance(data, dict) else -1
    if status == 3:  # NXDOMAIN
        return []
    if status != 0:
        raise SourceError(f"DNS {rtype} de {name}: {RCODES.get(status, f'código {status}')}")
    code = TYPE_CODES[rtype]
    answers = data.get("Answer") or []
    return [
        str(a.get("data", "")) for a in answers if isinstance(a, dict) and a.get("type") == code
    ]


def unquote_txt(txt: str) -> str:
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
