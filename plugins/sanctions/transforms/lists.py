"""Persona u organización → posibles coincidencias en las listas de sanciones (UE, OFAC, ONU).

Lee los cuatro conjuntos del paquete (`eu_fsf`, `ofac_sdn`, `ofac_cons`, `un_sc`), sin red. Una
persona solo se compara con individuos y una organización solo con entidades. Cada resultado es
un `rastro.SanctionsEntry` «LISTA · nombre» con el enlace «posible coincidencia (N)»: el nombre
parecido no prueba que sea la misma persona o empresa, y la entrada nunca se funde con la
entidad investigada (tipo distinto y valor propio). El umbral es el setting `min_score` (85 por
defecto, de 60 a 100). Si una lista falta o no se pudo actualizar, el aviso dice la fecha de sus
datos y se sigue con las demás; si ninguna se puede leer, el transform falla.
"""

from typing import Any

from rastro_sdk import transform
from rastro_sdk.datasets import DatasetAccessError, DatasetNotReady

LISTS = (
    ("sanctions.eu_fsf", "UE"),
    ("sanctions.ofac_sdn", "OFAC SDN"),
    ("sanctions.ofac_cons", "OFAC CONS"),
    ("sanctions.un_sc", "ONU"),
)
DISCLAIMER = (
    "Coincidencia aproximada por nombre: no prueba que sea la misma persona u organización. "
    "Contrasta siempre con la lista oficial; solo el Diario Oficial de la UE, el Tesoro de EE. UU. "
    "y el Consejo de Seguridad son auténticos."
)
MIN_SCORE_RANGE = (60, 100)
MAX_NAME = 300
PER_LIST = 10


class SanctionsError(Exception):
    """Error de configuración o de datos que se muestra tal cual en el panel de salida."""


def check_min_score(ctx: Any) -> int:
    raw = ctx.settings.get("min_score", 85)
    low, high = MIN_SCORE_RANGE
    if isinstance(raw, bool) or not isinstance(raw, int) or not low <= raw <= high:
        raise SanctionsError(f"min_score debe ser un entero entre {low} y {high}")
    return raw


def _name(entity: Any) -> str:
    name = " ".join(str(entity.value).split())
    if not name:
        raise SanctionsError("la entidad no tiene nombre")
    if len(name) > MAX_NAME:
        raise SanctionsError(f"el nombre es demasiado largo (más de {MAX_NAME} caracteres)")
    return name


async def _hits(ctx: Any, name: str, kind: str, threshold: int) -> list[tuple[str, Any]]:
    """(lista, coincidencia) de cada conjunto legible; avisa de los que no lo son."""
    out: list[tuple[str, Any]] = []
    errors: list[Exception] = []
    for dataset, label in LISTS:
        try:
            status = await ctx.datasets.status(dataset)
            if not status.ready:
                raise DatasetNotReady(dataset)
            found = await ctx.datasets.search(
                dataset, name, kind=kind, limit=PER_LIST, min_score=threshold
            )
        except (DatasetNotReady, DatasetAccessError) as exc:
            errors.append(exc)
            ctx.log("warning", f"lista {label} sin datos: {exc}")
            continue
        day = status.generation_at.date().isoformat() if status.generation_at else "?"
        if status.last_error:
            ctx.log("warning", f"lista {label}: no se pudo actualizar; datos del {day}")
        elif status.stale:
            ctx.log("warning", f"lista {label} desactualizada; datos del {day}")
        out += [(label, h) for h in found]
    if len(errors) == len(LISTS):
        raise errors[0]
    return out


def _entry(ctx: Any, label: str, hit: Any) -> Any:
    data = hit.data if isinstance(hit.data, dict) else {}
    props: dict[str, Any] = {
        "entry": f"{label} · {hit.name}",
        "list": label,
        "list_key": hit.key,
        "score": hit.score,
        "program": data.get("program"),
        "listed_at": data.get("listed_at"),
        "aliases": list(hit.aliases[:20]),
    }
    return ctx.entity(
        "rastro.SanctionsEntry",
        f"{label} · {hit.name}",
        link_label=f"posible coincidencia ({hit.score})",
        properties={k: v for k, v in props.items() if v not in (None, "", [])},
    )


async def _search(entity: Any, ctx: Any, kind: str) -> list[Any]:
    threshold = check_min_score(ctx)
    name = _name(entity)
    hits = await _hits(ctx, name, kind, threshold)
    hits.sort(key=lambda lh: (-lh[1].score, lh[0], lh[1].key))
    ctx.log("info", f"{len(hits)} posibles coincidencias con umbral {threshold}")
    return [_entry(ctx, label, hit) for label, hit in hits[: ctx.limit]]


@transform(
    id="sanctions.lists.person",
    active=False,
    input="rastro.Person",
    outputs=["rastro.SanctionsEntry"],
    version="1.0.0",
    display_name="Persona en listas de sanciones",
    description=(
        "Busca el nombre de la persona entre los individuos de las listas de sanciones de la UE, "
        "OFAC (SDN y consolidada) y la ONU. Solo posibles coincidencias por nombre, con su "
        "puntuación; no afirma que sea la misma persona. Consulta la copia local, sin red."
    ),
    source="Listas de sanciones (UE, OFAC, ONU)",
    source_id="lists",
    settings={"min_score": {"type": "integer", "default": 85}},
    datasets=[d for d, _ in LISTS],
    personal_data=True,
    disclaimer=DISCLAIMER,
    cache_ttl=0,
    transform_set="sanctions.lists",
)
async def person(entity: Any, ctx: Any) -> list[Any]:
    return await _search(entity, ctx, "person")


@transform(
    id="sanctions.lists.organization",
    active=False,
    input=["rastro.Organization", "rastro.Company"],
    outputs=["rastro.SanctionsEntry"],
    version="1.0.0",
    display_name="Organización en listas de sanciones",
    description=(
        "Busca el nombre de la organización o empresa entre las entidades de las listas de "
        "sanciones de la UE, OFAC (SDN y consolidada) y la ONU. Solo posibles coincidencias por "
        "nombre, con su puntuación; no afirma que sea la misma organización. Copia local, sin red."
    ),
    source="Listas de sanciones (UE, OFAC, ONU)",
    source_id="lists",
    settings={"min_score": {"type": "integer", "default": 85}},
    datasets=[d for d, _ in LISTS],
    disclaimer=DISCLAIMER,
    cache_ttl=0,
    transform_set="sanctions.lists",
)
async def organization(entity: Any, ctx: Any) -> list[Any]:
    return await _search(entity, ctx, "organization")
