"""Companies House (Reino Unido): empresa, administradores y titulares reales, con clave gratuita.

Autenticación Basic con la clave como usuario y contraseña vacía: va en la cabecera, nunca en la
URL, y los errores de la fuente se sustituyen por textos propios. Una petición por transform.
Los administradores y titulares reales son datos personales de un registro público (UK GDPR):
solo se guardan nombre, nacionalidad, mes y año de nacimiento y fechas del cargo; nunca sus
direcciones, que pueden ser su domicilio.
"""

import base64
import json
import re
from typing import Any
from urllib.parse import quote

import httpx

from rastro_sdk import transform
from rastro_sdk.errors import QuotaExhausted

from ._common import SourceError, compact, dedupe, entity_name, retry_after

BASE = "https://api.company-information.service.gov.uk"
SOURCE = "registries.companieshouse"
MAX_ITEMS = 50
MAX_BYTES = 4 * 1024 * 1024
NUMBER_RE = re.compile(r"^(?:[A-Z]{2}[0-9]{6}|[A-Z][0-9]{7}|[0-9]{1,8}|[A-Z]{2}[0-9]{5}[A-Z])$")
DISCLAIMER = (
    "Companies House ofrece su API gratis con clave (600 peticiones cada 5 minutos). Los "
    "administradores y titulares reales son datos personales de un registro público sujetos al "
    "UK GDPR: úsalos solo con una base legal y sin más finalidad que la de la investigación. La "
    "consulta sale a Companies House."
)
COMMON: dict[str, Any] = {
    "version": "1.0.0",
    "active": False,
    "source": "Companies House (Reino Unido)",
    "source_id": "companieshouse",
    "requires_api_key": "companieshouse",
    "rate_limit": "2/s",
    "cache_ttl": 86400,
    "disclaimer": DISCLAIMER,
    "transform_set": "registries.companieshouse",
}
ROLES = {
    "director": "administrador",
    "secretary": "secretario",
    "llp-member": "socio (LLP)",
    "llp-designated-member": "socio designado (LLP)",
    "corporate-director": "administrador (persona jurídica)",
    "nominee-director": "administrador nominal",
}


def _text(value: Any, limit: int = 200) -> str:
    return " ".join(value.split())[:limit] if isinstance(value, str) else ""


def company_number(raw: Any) -> str | None:
    """Número de empresa de 8 caracteres, o `None` si no tiene esa forma."""
    text = _text(raw, 20).upper()
    if not NUMBER_RE.match(text):
        return None
    return text.zfill(8) if text.isdigit() else text


def _number_of(entity: Any) -> str:
    """Número de la empresa: el valor de la entidad o su propiedad `company_number`."""
    props = getattr(entity, "properties", None)
    candidates = [entity.value, props.get("company_number") if isinstance(props, dict) else None]
    for raw in candidates:
        if (number := company_number(raw)) is not None:
            return number
    raise SourceError(
        "hace falta el número de empresa de Companies House (busca primero por nombre y usa "
        "el resultado)"
    )


async def _get(ctx: Any, path: str, params: dict[str, str] | None = None) -> Any:
    key = str(ctx.api_key or "").strip()  # una clave en blanco es como no tenerla
    if not key:
        raise SourceError("falta la clave de Companies House: añádela en los ajustes")
    auth = base64.b64encode(f"{key}:".encode()).decode()
    url = f"{BASE}{path}"
    try:
        resp = await ctx.http.get(
            url,
            params=params,
            headers={"Authorization": f"Basic {auth}", "Accept": "application/json"},
        )
    except httpx.HTTPError:
        raise SourceError("no se pudo contactar con Companies House") from None
    ctx.raw(resp.content, url + (f"?{httpx.QueryParams(params)}" if params else ""))
    code = resp.status_code
    if code == 429:
        raise QuotaExhausted(SOURCE, retry_after(resp.headers))
    if code in (401, 403):
        raise SourceError("clave de Companies House rechazada")
    if code == 404:
        return None
    if code != 200:
        raise SourceError(f"Companies House respondió {code}")
    if len(resp.content) > MAX_BYTES:
        raise SourceError("Companies House devolvió una respuesta demasiado grande")
    try:
        data = json.loads(resp.content)
    except (ValueError, RecursionError):
        raise SourceError("Companies House no devolvió JSON válido") from None
    if not isinstance(data, dict):
        raise SourceError("Companies House devolvió una respuesta inesperada")
    return data


def _items(data: dict[str, Any], limit: int) -> list[dict[str, Any]]:
    rows = data.get("items")
    return (
        [r for r in rows[:MAX_ITEMS] if isinstance(r, dict)][:limit]
        if isinstance(rows, list)
        else []
    )


def _page(ctx: Any) -> dict[str, str]:
    return {"items_per_page": str(max(1, min(ctx.limit, MAX_ITEMS)))}


def _address(ctx: Any, addr: Any) -> Any | None:
    if not isinstance(addr, dict):
        return None
    street = ", ".join(
        p for p in (_text(addr.get("address_line_1")), _text(addr.get("address_line_2"))) if p
    )
    city, post = _text(addr.get("locality")), _text(addr.get("postal_code"), 20)
    country = _text(addr.get("country"), 60)
    name = ", ".join(p for p in (street, city, post, country) if p)
    if not name:
        return None
    props = compact({"street": street, "city": city, "postal_code": post})
    return ctx.entity("rastro.Address", name, link_label="domicilio social", properties=props)


def _snippet_address(row: dict[str, Any]) -> str:
    return _text(row.get("address_snippet"), 300)


async def _search(ctx: Any, entity: Any, name: str) -> list[Any]:
    data = await _get(ctx, "/search/companies", {"q": name, **_page(ctx)})
    out = []
    for row in _items(data or {}, ctx.limit):
        title, number = _text(row.get("title")), company_number(row.get("company_number"))
        if not title or number is None:
            continue
        props = compact(
            {
                "company_number": number,
                "company_status": _text(row.get("company_status"), 40),
                "incorporated_on": _text(row.get("date_of_creation"), 10),
                "address": _snippet_address(row),
            }
        )
        out.append(
            ctx.entity("rastro.Company", title, link_label="posible coincidencia", properties=props)
        )
    if not out:
        ctx.log("info", f"Companies House no tiene empresas llamadas «{name}»")
    return dedupe(out, key=lambda e: e.properties["company_number"])


@transform(
    id="registries.companieshouse.company",
    input=["rastro.Company", "rastro.Organization"],
    outputs=["rastro.Company", "rastro.Address"],
    display_name="Empresa del Reino Unido (Companies House)",
    description=(
        "Con el número de empresa: estado, tipo, fecha de constitución y domicilio social. Con "
        "el nombre: hasta 50 empresas candidatas con su número (no se adivina cuál es). Necesita "
        "la clave gratuita de Companies House."
    ),
    personal_data=False,
    **COMMON,
)
async def company(entity: Any, ctx: Any) -> list[Any]:
    props = getattr(entity, "properties", None)
    number = company_number(entity.value) or company_number(
        props.get("company_number") if isinstance(props, dict) else None
    )
    if number is None:
        return await _search(ctx, entity, entity_name(entity))
    data = await _get(ctx, f"/company/{quote(number, safe='')}")
    if data is None:
        ctx.log("info", f"Companies House no tiene la empresa {number}")
        return []
    own_props = compact(
        {
            "company_number": _text(data.get("company_number"), 12) or number,
            "company_status": _text(data.get("company_status"), 40),
            "company_type": _text(data.get("type"), 60),
            "jurisdiction": _text(data.get("jurisdiction"), 40),
            "incorporated_on": _text(data.get("date_of_creation"), 10),
            "dissolved_on": _text(data.get("date_of_cessation"), 10),
        }
    )
    out = [ctx.entity(entity.type_id, entity.value, properties=own_props)]
    if addr := _address(ctx, data.get("registered_office_address")):
        out.append(addr)
    return out[: ctx.limit]


def person_name(raw: Any) -> str:
    """«SMITH, John Michael» → «John Michael Smith»; deja en paz lo que no tenga esa forma."""
    text = _text(raw, 200)
    if ", " not in text:
        return text
    surname, _, forenames = text.partition(", ")
    surname = surname.title() if surname.isupper() else surname
    return f"{forenames.strip()} {surname}".strip()


def _birth(raw: Any) -> str:
    if not isinstance(raw, dict):
        return ""
    year, month = raw.get("year"), raw.get("month")
    ok = isinstance(year, int) and not isinstance(year, bool) and 1800 < year < 2200
    if not ok:
        return ""
    if isinstance(month, int) and not isinstance(month, bool) and 1 <= month <= 12:
        return f"{year}-{month:02d}"
    return str(year)


def _party(ctx: Any, name: str, corporate: bool, row: dict[str, Any], label: str) -> Any:
    link = compact(
        {
            "appointed_on": _text(row.get("appointed_on") or row.get("notified_on"), 10),
            "resigned_on": _text(row.get("resigned_on") or row.get("ceased_on"), 10),
        }
    )
    if corporate:
        org = ctx.entity("rastro.Organization", name, link_label=label)
        org.link_properties.update(link)
        return org
    props = compact(
        {
            "nationality": _text(row.get("nationality"), 60),
            "country_of_residence": _text(row.get("country_of_residence"), 60),
            "birth_year_month": _birth(row.get("date_of_birth")),
        }
    )
    person = ctx.entity("rastro.Person", name, link_label=label, properties=props)
    person.link_properties.update(link)
    return person


@transform(
    id="registries.companieshouse.officers",
    input=["rastro.Company", "rastro.Organization"],
    outputs=["rastro.Person", "rastro.Organization"],
    display_name="Administradores de la empresa (Companies House)",
    description=(
        "Administradores, secretarios y socios (hasta 50) de una empresa del Reino Unido, con su "
        "cargo y fechas de nombramiento y cese. Solo nombre, nacionalidad y mes y año de "
        "nacimiento: nunca sus direcciones. Datos personales (UK GDPR)."
    ),
    personal_data=True,
    **COMMON,
)
async def officers(entity: Any, ctx: Any) -> list[Any]:
    number = _number_of(entity)
    data = await _get(ctx, f"/company/{quote(number, safe='')}/officers", _page(ctx))
    if data is None:
        ctx.log("info", f"Companies House no tiene la empresa {number}")
        return []
    out = []
    for row in _items(data, ctx.limit):
        name = person_name(row.get("name"))
        if not name:
            continue
        role = _text(row.get("officer_role"), 40)
        label = ROLES.get(role, role or "cargo")
        out.append(_party(ctx, name, isinstance(row.get("identification"), dict), row, label))
    return out[: ctx.limit]


@transform(
    id="registries.companieshouse.psc",
    input=["rastro.Company", "rastro.Organization"],
    outputs=["rastro.Person", "rastro.Organization"],
    display_name="Titulares reales de la empresa (Companies House)",
    description=(
        "Personas y entidades con control significativo (PSC, hasta 50) de una empresa del "
        "Reino Unido, con su fecha de alta y de baja. Solo nombre, nacionalidad y mes y año de "
        "nacimiento: nunca sus direcciones. Datos personales (UK GDPR)."
    ),
    personal_data=True,
    **COMMON,
)
async def psc(entity: Any, ctx: Any) -> list[Any]:
    number = _number_of(entity)
    path = f"/company/{quote(number, safe='')}/persons-with-significant-control"
    data = await _get(ctx, path, _page(ctx))
    if data is None:
        ctx.log("info", f"Companies House no tiene titulares reales de la empresa {number}")
        return []
    out = []
    for row in _items(data, ctx.limit):
        kind = _text(row.get("kind"), 120)
        name = _text(row.get("name"), 200)
        if not name or "statement" in kind:
            continue
        individual = kind.startswith("individual-")
        if individual and not isinstance(row.get("name_elements"), dict):
            name = person_name(name)
        out.append(_party(ctx, name, not individual, row, "titular real (PSC)"))
    return out[: ctx.limit]
