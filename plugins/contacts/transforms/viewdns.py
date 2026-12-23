"""Correo, persona u organización → dominios registrados con ese dato (ViewDNS Reverse WHOIS).

La clave de ViewDNS va **en la consulta** de la URL (`apikey`): se manda como parámetro y a
`ctx.raw` se le pasa la URL con marcadores, sin la clave ni el término. Los errores de red se
sustituyen por textos propios porque el de `httpx` repite la URL. Solo se lee la primera página.
"""

from typing import Any

from rastro_sdk import transform

from ._common import SourceError, body_json, call, dict_rows, domains_out, record, require_key, term

URL = "https://api.viewdns.info/reversewhois/"
PROVENANCE_URL = "https://api.viewdns.info/reversewhois/?q={termino}&output=json"
LABEL = "ViewDNS"
DISCLAIMER = (
    "El correo, nombre u organización buscado se envía a ViewDNS (viewdns.info), un tercero con "
    "sede en Australia, y la clave viaja en la URL de la consulta. La licencia es revocable y no "
    "permite redistribuir los datos. Cada consulta gasta una de las de tu clave (250 de prueba "
    "en la gratuita). Se guardan solo los dominios, su fecha de alta y el registrador."
)


@transform(
    id="contacts.viewdns.reverse_whois",
    active=False,
    input=["rastro.EmailAddress", "rastro.Person", "rastro.Organization"],
    outputs=["rastro.Domain"],
    version="1.0.0",
    source="ViewDNS",
    source_id="viewdns",
    requires_api_key="viewdns",
    display_name="Dominios del titular (WHOIS inverso, ViewDNS)",
    description=(
        "Dominios cuyo WHOIS lleva este correo, nombre u organización, con fecha de alta y "
        "registrador. Necesita la clave de ViewDNS."
    ),
    personal_data=True,
    disclaimer=DISCLAIMER,
    rate_limit="1/s",
    cache_ttl=86400,
)
async def reverse_whois(entity: Any, ctx: Any) -> list[Any]:
    query = term(entity.value)
    key = require_key(ctx, LABEL)
    resp = await call(
        ctx,
        "GET",
        URL,
        source="viewdns",
        label=LABEL,
        params={"q": query, "apikey": key, "output": "json", "page": "1"},
    )
    data = body_json(resp, LABEL)
    inner = data.get("response") if isinstance(data, dict) else None
    inner = inner if isinstance(inner, dict) else {}
    if inner.get("error"):
        if "api key" in str(inner["error"]).lower():
            raise SourceError(f"clave de {LABEL} rechazada")
        raise SourceError(f"{LABEL} devolvió un error")
    rows = [
        (m.get("domain"), m.get("created_date"), m.get("registrar"))
        for m in dict_rows(inner.get("matches"))
    ]
    out = domains_out(ctx, rows, LABEL, "dominio del titular")
    record(ctx, [{"domain": e.value, **e.properties} for e in out], PROVENANCE_URL)
    return out
