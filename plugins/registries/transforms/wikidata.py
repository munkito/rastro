"""Wikidata (SPARQL, CC0): identificadores, filiales y matriz de empresas y cargos de personas.

`query.wikidata.org/sparql` (60 s de cómputo por minuto, 5 consultas en paralelo por IP) exige un
User-Agent con contacto: lo pone el núcleo con `RASTRO_CONTACT_EMAIL` (`user_agent: contact`).
Se busca por la etiqueta exacta (es o en); con varias entidades con el mismo nombre no se elige
ninguna. La persona solo sale si tiene ficha pública en Wikidata.
"""

from typing import Any

from rastro_sdk import transform

from ._common import compact, dedupe, entity_name, get_json
from .wikidata_sparql import bindings, day, organization_query, person_query, qid

ENDPOINT = "https://query.wikidata.org/sparql"
MAX_POSITIONS = 50
ERRORS = {
    400: "Wikidata rechazó la consulta",
    500: "Wikidata falló al ejecutar la consulta",
    503: "Wikidata no está disponible ahora mismo",
    504: "Wikidata tardó demasiado en responder (consulta cortada a los 60 s)",
}

# Decisión de Claude (22/12/2026), revisable: como en Nominatim, el nombre sale a un tercero.
PERSON_DISCLAIMER = (
    "El nombre de la persona se envía a Wikidata (Wikimedia Foundation), un tercero. Los datos de "
    "Wikidata son públicos (CC0), pero un nombre y sus cargos son datos personales: úsalo solo "
    "con una base jurídica y para personas con presencia pública."
)

COMMON: dict[str, Any] = {
    "version": "1.0.0",
    "source": "Wikidata Query Service (CC0)",
    "source_id": "wikidata",
    "active": False,
    "rate_limit": "5/s",
    "cache_ttl": 7 * 86400,
    "timeout": 75,
}


async def run_query(ctx: Any, query: str) -> list[dict[str, str]]:
    body = await get_json(
        ctx,
        ENDPOINT,
        source="wikidata",
        params={"query": query, "format": "json"},
        headers={"Accept": "application/sparql-results+json"},
        errors=ERRORS,
    )
    return bindings(body)


def single_item(ctx: Any, rows: list[dict[str, str]], name: str) -> list[dict[str, str]]:
    """Filas de la única entidad que se llama así; vacío (con aviso) si hay cero o varias."""
    ids = dedupe([q for r in rows if (q := qid(r.get("item", "")))])
    if not ids:
        ctx.log("info", f"Wikidata no tiene ninguna entidad llamada «{name}»")
        return []
    if len(ids) > 1:
        ctx.log(
            "warning",
            f"{len(ids)} entidades de Wikidata se llaman «{name}» "
            f"({', '.join(ids[:5])}); no se elige ninguna",
        )
        return []
    return [r for r in rows if qid(r.get("item", "")) == ids[0]]


def _related(ctx: Any, rows: list[dict[str, str]], key: str, label: str, link: str) -> list[Any]:
    seen: dict[str, str] = {}
    for r in rows:
        ref, text = qid(r.get(key, "")), r.get(f"{key}Label", "")
        if ref and text and text != ref:
            seen.setdefault(ref, text)
    return [
        ctx.entity("rastro.Organization", text, link_label=link, properties={"wikidata_id": ref})
        for ref, text in seen.items()
    ][:20]


@transform(
    id="registries.wikidata.organization",
    input=["rastro.Organization", "rastro.Company"],
    outputs=["rastro.Organization", "rastro.Company"],
    display_name="Empresa en Wikidata",
    description=(
        "Identificadores (Wikidata, LEI, CIK, web), matriz y filiales de la organización con ese "
        "nombre exacto."
    ),
    personal_data=False,
    **COMMON,
)
async def wikidata_organization(entity: Any, ctx: Any) -> list[Any]:
    name = entity_name(entity)
    rows = single_item(ctx, await run_query(ctx, organization_query(name)), name)
    if not rows:
        return []
    first = rows[0]
    props = compact(
        {
            "wikidata_id": qid(first["item"]),
            "lei": next((r["lei"] for r in rows if r.get("lei")), None),
            "cik": next((r["cik"] for r in rows if r.get("cik")), None),
            "website": next(
                (r["website"] for r in rows if r.get("website", "").startswith("https://")), None
            ),
        }
    )
    out = [ctx.entity(entity.type_id, entity.value, properties=props)]
    out += _related(ctx, rows, "parent", "matriz", "matriz")
    out += _related(ctx, rows, "sub", "filial", "filial")
    return out[: ctx.limit]


@transform(
    id="registries.wikidata.person",
    input="rastro.Person",
    outputs=["rastro.Person"],
    display_name="Persona pública en Wikidata",
    description=(
        "Identificadores (Wikidata, VIAF) y cargos con fechas de la persona con ese nombre exacto, "
        "si tiene ficha pública en Wikidata. Son datos personales: hace falta base jurídica."
    ),
    personal_data=True,
    disclaimer=PERSON_DISCLAIMER,
    **COMMON,
)
async def wikidata_person(entity: Any, ctx: Any) -> list[Any]:
    name = entity_name(entity)
    rows = single_item(ctx, await run_query(ctx, person_query(name)), name)
    if not rows:
        return []
    positions: list[dict[str, Any]] = []
    for r in rows:
        label = r.get("positionLabel", "")
        if r.get("position") and label and label != qid(r["position"]):
            positions.append(
                compact(
                    {
                        "position": label,
                        "start": day(r.get("start", "")),
                        "end": day(r.get("end", "")),
                    }
                )
            )
    props = compact(
        {
            "wikidata_id": qid(rows[0]["item"]),
            "viaf": next((r["viaf"] for r in rows if r.get("viaf")), None),
            "positions": dedupe(positions, key=lambda p: tuple(sorted(p.items())))[:MAX_POSITIONS],
        }
    )
    if len(props) == 1:
        ctx.log("info", "la ficha de Wikidata no trae identificadores ni cargos")
    return [ctx.entity(entity.type_id, entity.value, properties=props)]
