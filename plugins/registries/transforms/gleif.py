"""GLEIF: datos de la entidad con LEI (nombre legal, estado, direcciones) y su cadena de matrices.

API pública sin clave (`api.gleif.org/api/v1`, datos CC0). Se busca por nombre legal exacto
(comparado sin acentos ni mayúsculas); si el nombre es ambiguo no se adivina. Matriz directa y
última se siguen por los enlaces `direct-parent` con un tope de 6 niveles y cortando los ciclos.
"""

import re
from typing import Any

from rastro_sdk import transform
from rastro_sdk.datasets import normalize_name

from ._common import SourceError, compact, dedupe, entity_name, get_json

BASE = "https://api.gleif.org/api/v1"
HOST = "api.gleif.org"
LEI_RE = re.compile(r"^[A-Z0-9]{18}[0-9]{2}$")
MAX_CHAIN = 6
PAGE = "10"
MAX_NAME = 512  # un nombre legal más largo no es un nombre real: se salta sin normalizarlo
ERRORS = {
    400: "GLEIF rechazó la consulta (parámetros no válidos)",
    404: "GLEIF no tiene ese LEI",
}


def _text(value: Any) -> str:
    return " ".join(value.split()) if isinstance(value, str) else ""


def _attrs(record: Any) -> dict[str, Any]:
    attrs = record.get("attributes") if isinstance(record, dict) else None
    return attrs if isinstance(attrs, dict) else {}


def _entity(record: Any) -> dict[str, Any]:
    ent = _attrs(record).get("entity")
    return ent if isinstance(ent, dict) else {}


def legal_name(record: Any) -> str:
    name = _entity(record).get("legalName")
    return _text(name.get("name")) if isinstance(name, dict) else ""


def lei_of(record: Any) -> str:
    lei = _attrs(record).get("lei") or (record.get("id") if isinstance(record, dict) else "")
    return lei if isinstance(lei, str) and LEI_RE.fullmatch(lei) else ""


def address_of(raw: Any) -> dict[str, str]:
    if not isinstance(raw, dict):
        return {}
    lines = [_text(x) for x in raw.get("addressLines") or [] if isinstance(x, str)]
    return compact(
        {
            "street": ", ".join(line for line in lines if line),
            "city": _text(raw.get("city")),
            "postal_code": _text(raw.get("postalCode")),
            "country": _text(raw.get("country")),
        }
    )


def address_value(addr: dict[str, str]) -> str:
    place = " ".join(p for p in (addr.get("postal_code"), addr.get("city")) if p)
    return ", ".join(p for p in (addr.get("street"), place, addr.get("country")) if p)


def parent_link(record: Any, kind: str) -> str:
    """URL del registro de la matriz (`direct-parent` o `ultimate-parent`), solo de GLEIF."""
    rel = (record.get("relationships") or {}).get(kind) if isinstance(record, dict) else None
    links = rel.get("links") if isinstance(rel, dict) else None
    url = links.get("lei-record") if isinstance(links, dict) else None
    if isinstance(url, str) and url.startswith(f"https://{HOST}/api/v1/lei-records/"):
        return url
    return ""


def _one(body: Any) -> Any:
    data = body.get("data") if isinstance(body, dict) else None
    return data if isinstance(data, dict) else None


def _has_name(record: Any, wanted: str) -> bool:
    if not isinstance(record, dict):
        return False
    raw = _entity(record).get("legalName")
    raw = raw.get("name") if isinstance(raw, dict) else None
    if not isinstance(raw, str) or len(raw) > MAX_NAME:
        return False
    return normalize_name(_text(raw)) == wanted


async def find_record(ctx: Any, name: str, lei: str) -> Any | None:
    if lei:
        return _one(await get_json(ctx, f"{BASE}/lei-records/{lei}", source="gleif", errors=ERRORS))
    if len(name) > MAX_NAME:
        raise SourceError(f"el nombre es demasiado largo para GLEIF (máximo {MAX_NAME})")
    wanted = normalize_name(name)
    found: list[Any] = []
    for field in ("filter[entity.legalName]", "filter[fulltext]"):
        body = await get_json(
            ctx,
            f"{BASE}/lei-records",
            source="gleif",
            params={field: name, "page[size]": PAGE},
            errors=ERRORS,
        )
        data = body.get("data") if isinstance(body, dict) else None
        data = data[: int(PAGE)] if isinstance(data, list) else []  # nunca más de lo pedido
        records = [r for r in data if _has_name(r, wanted)]
        found = [r for r in records if lei_of(r)]
        if found:
            break
    # varias con el mismo nombre (sucursales, fondos…): activas primero, luego la sociedad general
    for keep in (
        lambda r: _entity(r).get("status") == "ACTIVE",
        lambda r: _entity(r).get("category") == "GENERAL",
    ):
        found = [r for r in found if keep(r)] or found
    if len(found) > 1:
        leis = ", ".join(lei_of(r) for r in found[:5])
        ctx.log(
            "warning",
            f"{len(found)} entidades de GLEIF se llaman igual ({leis}); no se elige ninguna",
        )
        return None
    if not found:
        ctx.log("info", f"GLEIF no tiene ninguna entidad llamada «{name}»")
        return None
    return found[0]


async def parent_chain(ctx: Any, record: Any) -> list[Any]:
    """Matrices desde la directa hasta la última, sin repetir (ciclo: se corta)."""
    visited = {lei_of(record)}
    chain: list[Any] = []
    current = record
    while len(chain) < MAX_CHAIN:
        url = parent_link(current, "direct-parent")
        if not url:
            break
        parent = _one(await get_json(ctx, url, source="gleif", errors=ERRORS, missing_ok=True))
        lei = lei_of(parent)
        if parent is None or not lei:
            break
        if lei in visited:
            ctx.log("warning", f"cadena de matrices circular en {lei}: se corta")
            break
        visited.add(lei)
        chain.append(parent)
        current = parent
    else:
        ctx.log("warning", f"cadena de matrices de más de {MAX_CHAIN} niveles: se corta")
    return chain


def _org(ctx: Any, record: Any, label: str) -> Any:
    ent = _entity(record)
    jurisdiction = _text(ent.get("jurisdiction"))
    return ctx.entity(
        "rastro.Organization",
        legal_name(record),
        link_label=label,
        properties=compact({"lei": lei_of(record), "country": jurisdiction[:2]}),
    )


@transform(
    id="registries.gleif.organization",
    active=False,
    input=["rastro.Organization", "rastro.Company"],
    outputs=["rastro.Organization", "rastro.Company", "rastro.Address"],
    version="1.0.0",
    source="GLEIF API v1 (CC0)",
    source_id="gleif",
    display_name="Entidad en GLEIF (LEI y matrices)",
    description=(
        "Código LEI, estado, jurisdicción y direcciones de la entidad, y su matriz directa y "
        "última. "
        "Busca por el nombre legal exacto (o por el LEI si la entidad ya lo tiene)."
    ),
    rate_limit="1/s",
    cache_ttl=7 * 86400,
    personal_data=False,
    timeout=60,
)
async def gleif_organization(entity: Any, ctx: Any) -> list[Any]:
    name = entity_name(entity)
    lei = _text(entity.properties.get("lei")).upper() if entity.properties else ""
    if lei and not LEI_RE.fullmatch(lei):
        raise SourceError(f"{lei!r} no es un LEI válido (20 caracteres)")
    record = await find_record(ctx, name, lei)
    if record is None:
        return []
    ent = _entity(record)
    registration = _attrs(record).get("registration")
    props = compact(
        {
            "lei": lei_of(record),
            "lei_status": ent.get("status"),
            "lei_registration": registration.get("status")
            if isinstance(registration, dict)
            else None,
            "legal_name": legal_name(record),
            "jurisdiction": ent.get("jurisdiction"),
            "registered_as": _text(ent.get("registeredAs")),
            "category": ent.get("category"),
        }
    )
    out = [ctx.entity(entity.type_id, entity.value, properties=props)]
    legal, hq = address_of(ent.get("legalAddress")), address_of(ent.get("headquartersAddress"))
    for addr, label in ((legal, "domicilio legal"), (hq if hq != legal else {}, "sede central")):
        if value := address_value(addr):
            out.append(ctx.entity("rastro.Address", value, link_label=label, properties=addr))
    chain = await parent_chain(ctx, record)
    if chain:
        out.append(_org(ctx, chain[0], "matriz directa"))
        if len(chain) > 1:
            out.append(_org(ctx, chain[-1], "matriz última"))
    return dedupe(out, key=lambda e: (e.type_id, e.value, e.link_label))[: ctx.limit]
