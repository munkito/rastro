"""Correo, persona u organización → dominios registrados con ese dato (WhoisXML Reverse WHOIS v2).

La clave va en la cabecera `X-Authentication-Token` y el término en el cuerpo JSON: la URL de
procedencia no lleva ninguno de los dos. Cada consulta (`mode: purchase`) gasta 1 crédito. Solo
se lee la primera página; `nextPageSearchAfter` se ignora.
"""

from typing import Any

from rastro_sdk import transform

from ._common import body_json, call, domains_out, record, require_key, term

URL = "https://reverse-whois.whoisxmlapi.com/api/v2"
LABEL = "WhoisXML"
DISCLAIMER = (
    "El correo, nombre u organización buscado se envía a WhoisXML API (whoisxmlapi.com), un "
    "tercero con sede en EE. UU. Cada consulta gasta 1 crédito (500 gratis al abrir la cuenta). "
    "Sus términos de uso no se han podido leer. Se guardan solo los dominios que devuelve."
)


def _row(item: Any) -> tuple[Any, Any, Any]:
    if isinstance(item, dict):
        name = item.get("domainName") or item.get("domain")
        return name, item.get("createdDate") or item.get("created_date"), item.get("registrarName")
    return item, None, None


@transform(
    id="contacts.whoisxml.reverse_whois",
    active=False,
    input=["rastro.EmailAddress", "rastro.Person", "rastro.Organization"],
    outputs=["rastro.Domain"],
    version="1.0.0",
    source="WhoisXML API",
    source_id="whoisxml",
    requires_api_key="whoisxml",
    display_name="Dominios del titular (WHOIS inverso, WhoisXML)",
    description=(
        "Dominios cuyo WHOIS lleva este correo, nombre u organización. Necesita la clave de "
        "WhoisXML API; cada consulta gasta 1 crédito."
    ),
    personal_data=True,
    disclaimer=DISCLAIMER,
    rate_limit="5/s",
    cache_ttl=86400,
)
async def reverse_whois(entity: Any, ctx: Any) -> list[Any]:
    query = term(entity.value)
    key = require_key(ctx, LABEL)
    resp = await call(
        ctx,
        "POST",
        URL,
        source="whoisxml",
        label=LABEL,
        headers={"X-Authentication-Token": key},
        json_body={
            "searchType": "current",
            "mode": "purchase",
            "responseFormat": "json",
            "basicSearchTerms": {"include": [query]},
        },
    )
    data = body_json(resp, LABEL)
    listed = data.get("domainsList") if isinstance(data, dict) else None
    rows = [_row(i) for i in listed] if isinstance(listed, list) else []
    out = domains_out(ctx, rows, LABEL, "dominio del titular")
    record(ctx, [{"domain": e.value, **e.properties} for e in out], URL)
    return out
