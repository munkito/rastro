"""BORME: personas y sociedades nombradas en los actos de una empresa (conjunto `registries.borme`).

Lee en local el conjunto de datos del BORME (sección A, actos inscritos en el Registro Mercantil);
no hace peticiones. El conjunto viene apagado hasta que el admin lo enciende en «Conjuntos de
datos» (guarda nombres de administradores de todas las sociedades publicadas). Cada persona o
sociedad nombrada sale con un enlace «<acto>: <cargo>» que lleva la fecha, la provincia y el enlace
al anuncio. Los actos van como propiedad `borme_acts` de la empresa (resumen, sin nombres).
El resultado no es oficial: solo lo es el PDF del BOE.
"""

import re
from dataclasses import replace
from typing import Any

from rastro_sdk import transform

from ._common import check_min_score, compact, dedupe, entity_name

DATASET = "registries.borme"
MAX_ACTS = 50
MAX_HITS = 100
_DOTTED = re.compile(r"(?<![\w.])(?:[^\W\d_]\.){2,}")
ACT_LABELS = {
    "appointment": "nombramiento",
    "cessation": "cese",
    "resignation": "dimisión",
    "reelection": "reelección",
    "revocation": "revocación",
    "appointment_cancellation": "cancelación de nombramiento",
}
DISCLAIMER = (
    "Datos extraídos por Rastro del texto del BORME: no son oficiales. Solo lo es el PDF del BOE "
    "(enlace en cada resultado). Los nombres de personas son datos personales."
)


def squash_dots(text: str) -> str:
    """«ACME S.L.» → «ACME SL»: el conjunto guarda también la forma sin puntos de las siglas."""
    return _DOTTED.sub(lambda m: m.group(0).replace(".", ""), text)


def _sorted_hits(hits: list[Any]) -> list[Any]:
    return sorted(hits, key=lambda h: (str(h.data.get("date", "")), h.key), reverse=True)


def acts_summary(hits: list[Any]) -> list[dict[str, Any]]:
    """Un resumen por acto, sin nombres de personas, del más reciente al más antiguo."""
    out: list[dict[str, Any]] = []
    for hit in hits:
        for act in hit.data.get("acts", []):
            out.append(
                compact(
                    {
                        "date": hit.data.get("date"),
                        "province": hit.data.get("province"),
                        "type": act.get("type"),
                        "label": act.get("label"),
                        "people": len(act.get("appointments", [])) or None,
                        "fields": act.get("fields"),
                        "text": act.get("text"),
                        "url": hit.data.get("url"),
                        "pdf": hit.data.get("pdf"),
                    }
                )
            )
    return out[:MAX_ACTS]


def people(ctx: Any, hits: list[Any]) -> list[Any]:
    out: list[Any] = []
    for hit in hits:
        for act in hit.data.get("acts", []):
            prefix = ACT_LABELS.get(act.get("type"))
            for ap in act.get("appointments", []) if prefix else []:
                kind = (
                    "rastro.Organization" if ap.get("kind") == "organization" else "rastro.Person"
                )
                ent = ctx.entity(
                    kind, ap["name"], link_label=f"{prefix}: {ap.get('role') or ap.get('code', '')}"
                )
                info = compact(
                    {
                        "date": hit.data.get("date"),
                        "province": hit.data.get("province"),
                        "act": act.get("type"),
                        "role_code": ap.get("code"),
                        "represented_by": ap.get("represented_by"),
                        "company": hit.name,
                        "match_score": hit.score,
                        "url": hit.data.get("url"),
                        "pdf": hit.data.get("pdf"),
                    }
                )
                out.append(replace(ent, link_properties=info))
    return out


@transform(
    id="registries.borme.company",
    active=False,
    input=["rastro.Company", "rastro.Organization"],
    outputs=["rastro.Person", "rastro.Organization", "rastro.Company"],
    version="1.0.0",
    source="BOE · BORME, sección A (conjunto registries.borme)",
    source_id="boe",
    display_name="Cargos y actos del BORME de la empresa",
    description=(
        "Personas y sociedades nombradas (nombramientos, ceses, reelecciones, revocaciones) en los "
        "anuncios del BORME de la empresa, con fecha y provincia, y sus actos. Lee el conjunto de "
        "datos «BORME», que el administrador debe activar. El resultado no es oficial: "
        "solo lo es el PDF del BOE."
    ),
    disclaimer=DISCLAIMER,
    settings={"min_score": {"type": "integer", "default": 90}},
    datasets=[DATASET],
    cache_ttl=0,
    personal_data=True,
)
async def borme_company(entity: Any, ctx: Any) -> list[Any]:
    name = entity_name(entity)
    min_score = check_min_score(ctx)
    status = await ctx.datasets.status(DATASET)
    if status.stale:
        day = status.generation_at.date().isoformat() if status.generation_at else "?"
        ctx.log(
            "warning",
            f"el conjunto BORME lleva más de tres intervalos sin actualizarse; datos del {day}",
        )
    hits = _sorted_hits(
        await ctx.datasets.search(
            DATASET, squash_dots(name), kind="organization", limit=MAX_HITS, min_score=min_score
        )
    )
    if not hits:
        ctx.log("info", f"sin anuncios del BORME para «{name}» en los días descargados")
        return []
    best = max(h.score for h in hits)
    if len({h.name for h in hits}) > 1:
        ctx.log(
            "info", f"el nombre coincide con varias sociedades del BORME (mejor puntuación {best})"
        )
    out = [ctx.entity(entity.type_id, entity.value, properties={"borme_acts": acts_summary(hits)})]
    out += dedupe(
        people(ctx, hits),
        key=lambda e: (e.type_id, e.value, e.link_label, e.link_properties.get("date")),
    )
    return out[: ctx.limit]
