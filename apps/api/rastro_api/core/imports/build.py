"""De lo que lee un formato (`ParsedGraph`) a las altas que entiende el motor (F4a-PLAN §1.2).

Función pura, sin BD: cada entidad y enlace se valida con las mismas reglas que una edición manual
(esquemas de la API y validación del tipo). Lo que no pasa se salta y se cuenta con su fila y
motivo, en vez de tumbar la importación entera. Los tipos que el catálogo no conoce entran como
`rastro.Unknown`, con el tipo original en la propiedad `tipo_origen`.
"""

import math
import re
import uuid
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from rastro_api.core.graph.model import MAX_PROPERTIES
from rastro_api.core.graph.schemas import EntitySet, NewEntity, NewLink
from rastro_api.core.graph.typeinfo import CatalogLike, type_info
from rastro_api.core.graph.validate import Problem, check_properties, check_value
from rastro_api.core.imports.provenance import clean_record
from rastro_sdk.formats import ParsedEntity, ParsedGraph, ParsedLink

UNKNOWN = "rastro.Unknown"
ORIGIN_PROP = "tipo_origen"
GRID_STEP = 140.0
MAX_SKIPPED_LISTED = 100
# Propiedades que se aceptan en bruto por entidad o enlace, antes de sanear (las vacías se
# descartan después, así que el tope es holgado: 10 veces el de después). Una tabla de 1000
# columnas sigue entrando; un `properties` con millones de claves se salta sin tocarlo (F8).
MAX_RAW_PROPERTIES = 10 * MAX_PROPERTIES
# La procedencia que declara el fichero no es del servidor: va con esta marca (F48).
IMPORTED_PREFIX = "Declarado en el fichero importado: "
_BAD_CHARS = re.compile(r"[^a-z0-9_]+")


_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


class TooMany(Exception):
    def __init__(self, entities: int, links: int) -> None:
        super().__init__(f"{entities} entidades y {links} enlaces")
        self.entities, self.links = entities, links


@dataclass
class Built:
    entities: list[dict[str, Any]] = field(default_factory=list)
    links: list[dict[str, Any]] = field(default_factory=list)
    skipped: list[dict[str, Any]] = field(default_factory=list)  # {row, reason}, 100 como mucho
    skipped_count: int = 0
    warnings: list[str] = field(default_factory=list)
    unknown_types: dict[str, int] = field(default_factory=dict)

    def skip(self, row: int | None, reason: str, **detail: str) -> None:
        """`detail` (código, tipo, valor) deja a la web traducir `reason`, que va en español."""
        self.skipped_count += 1
        if len(self.skipped) < MAX_SKIPPED_LISTED:
            self.skipped.append({"row": row, "reason": reason, **detail})


class TooManyProperties(Exception):
    pass


def prop_name(raw: str, taken: set[str], counters: dict[str, int] | None = None) -> str:
    """Un nombre válido de propiedad (`[a-z][a-z0-9_]{0,63}`) que no choca con los ya usados.
    `counters` recuerda el siguiente sufijo de cada nombre base: con muchas colisiones el coste
    total sigue siendo lineal."""
    base = _BAD_CHARS.sub("_", raw.strip().lower()).strip("_") or "propiedad"
    if not base[0].isalpha():
        base = "p_" + base
    base = base[:64]
    name, n = base, counters.get(base, 2) if counters is not None else 2
    while name in taken:
        suffix = f"_{n}"
        name, n = base[: 64 - len(suffix)] + suffix, n + 1
    if counters is not None:
        counters[base] = n
    return name


def _properties(raw: dict[str, Any]) -> dict[str, Any]:
    if len(raw) > MAX_RAW_PROPERTIES:
        raise TooManyProperties
    out: dict[str, Any] = {}
    taken: set[str] = set()  # un solo conjunto que crece: copiarlo por clave era cuadrático
    counters: dict[str, int] = {}
    for k, v in raw.items():
        if v is None or (isinstance(v, str) and not v.strip()):
            continue
        name = prop_name(str(k), taken, counters)
        taken.add(name)
        out[name] = v
    return out


def _first_error(exc: ValidationError) -> str:
    err = exc.errors()[0]
    where = ".".join(str(p) for p in err["loc"])
    return f"{where}: {err['msg']}" if where else str(err["msg"])


def _renew(
    records: list[dict[str, Any]], record: dict[str, Any], built: Built
) -> list[dict[str, Any]]:
    """La procedencia que trae el fichero, como lo que es: algo que el fichero declara. Se
    guarda con el actor, la fecha y el hash de ESTA importación (quien subió el fichero); lo que
    el fichero dice va aparte, en `parameters.declared_in_file`, y el nombre de la fuente lleva
    la marca. Nunca como un registro que el servidor hubiera escrito (F48)."""
    out = []
    for rec in records:
        clean = clean_record(rec) if isinstance(rec, dict) else None
        if clean is None:
            built.warnings.append(
                "Se ha descartado un registro de procedencia incompleto o no válido"
            )
            continue
        declared = {
            k: clean[k]
            for k in (
                "transform_id",
                "transform_version",
                "executed_by",
                "executed_at",
                "source_name",
                "source_url",
                "raw_response_sha256",
                "parameters",
            )
        }
        out.append(
            {
                **record,
                "id": str(uuid.uuid4()),
                "source_name": (IMPORTED_PREFIX + clean["source_name"])[:200],
                "parameters": {**record.get("parameters", {}), "declared_in_file": declared},
            }
        )
    return out


def _with_record(base: dict[str, Any]) -> dict[str, Any]:
    return {**base, "id": str(uuid.uuid4())}


def _entity(
    e: ParsedEntity, tmp: str, catalog: CatalogLike, record: dict[str, Any], built: Built
) -> dict[str, Any] | None:
    try:
        type_id, props = e.type_id, _properties(e.properties)
    except TooManyProperties:
        built.skip(
            e.row,
            f"{e.value[:80]!r}: demasiadas propiedades",
            code="too_many_properties",
        )
        return None
    px, py = e.x if e.x is not None else math.nan, e.y if e.y is not None else math.nan
    placed = math.isfinite(px) and math.isfinite(py)
    if type_info(catalog, type_id) is None:
        built.unknown_types[type_id] = built.unknown_types.get(type_id, 0) + 1
        props.setdefault(ORIGIN_PROP, str(type_id)[:200])
        type_id = UNKNOWN
    try:
        NewEntity(
            tmp_id=tmp,
            type_id=type_id,
            value=e.value,
            properties=props or None,
            x=px if placed else 0.0,
            y=py if placed else 0.0,
            note=e.note,
            weight=e.weight,
            bookmark=e.bookmark,
        )
        extra = {"display_overrides": e.display_overrides, "overlays": e.overlays}
        EntitySet.model_validate(
            {**{k: v for k, v in extra.items() if v}, "pinned": bool(e.pinned)}
        )
        info = type_info(catalog, type_id)
        assert info is not None
        check_properties(info, props, check_value(info, e.value))
    except ValidationError as exc:
        built.skip(e.row, f"{e.value[:80]!r}: {_first_error(exc)}")
        return None
    except Problem as exc:
        # lo que se enseña va sin controles: Postgres no guarda NUL en JSONB y el resto no se ve
        shown = _CONTROL.sub("\ufffd", e.value[:80])
        name = (catalog.get(type_id) or {}).get("display_name")
        if exc.kind == "invalid_value" and exc.loc == ("value",) and name:
            built.skip(
                e.row,
                f"«{shown}» no es válido como {name}",
                code="invalid_value",
                type_id=type_id,
                value=shown,
            )
        else:
            built.skip(e.row, f"{shown!r}: {exc.msg}")
        return None
    item: dict[str, Any] = {
        "tmp_id": tmp,
        "type_id": type_id,
        "value": e.value,
        "properties": props,
        "note": e.note,
        "weight": e.weight,
        "bookmark": e.bookmark,
        "pinned": e.pinned,
        "_provenance": [*_renew(e.provenance, record, built), _with_record(record)],
    }
    if placed:
        item["x"], item["y"] = px, py
    if e.display_overrides:
        item["display_overrides"] = e.display_overrides
    if e.overlays:
        item["overlays"] = e.overlays
    return item


def _link(
    lk: ParsedLink, n: int, refs: dict[str, str], record: dict[str, Any], built: Built
) -> dict[str, Any] | None:
    src, dst = refs.get(lk.source), refs.get(lk.target)
    if src is None or dst is None:
        built.skip(None, f"Enlace {n + 1}: falta uno de sus extremos")
        return None
    tmp = f"l{n}"
    try:
        props = _properties(lk.properties)
    except TooManyProperties:
        built.skip(None, f"Enlace {n + 1}: demasiadas propiedades", code="too_many_properties")
        return None
    try:
        NewLink(
            tmp_id=tmp,
            source_id=src,
            target_id=dst,
            label=lk.label,
            direction=lk.direction,
            style=lk.style,
            thickness=lk.thickness,
            color=lk.color,
            properties=props or None,
        )
    except ValidationError as exc:
        built.skip(None, f"Enlace {n + 1}: {_first_error(exc)}")
        return None
    item: dict[str, Any] = {
        "tmp_id": tmp,
        "source_id": src,
        "target_id": dst,
        "label": lk.label,
        "direction": lk.direction,
        "style": lk.style,
        "thickness": lk.thickness,
        "properties": props,
        "_count": max(1, min(int(lk.count), 1_000_000_000)),
        "_manual": bool(lk.manual),
        "_provenance": [*_renew(lk.provenance, record, built), _with_record(record)],
    }
    if lk.color:
        item["color"] = lk.color
    return item


def place_missing(items: list[dict[str, Any]], origin: tuple[float, float]) -> None:
    """Las que no traen posición van en rejilla, a la derecha de lo que ya hay en el grafo."""
    loose = [it for it in items if "x" not in it]
    side = max(1, math.ceil(math.sqrt(len(loose))))
    for i, it in enumerate(loose):
        it["x"] = origin[0] + (i % side) * GRID_STEP
        it["y"] = origin[1] + (i // side) * GRID_STEP


def build(
    parsed: ParsedGraph,
    catalog: CatalogLike,
    *,
    record: dict[str, Any],
    origin: tuple[float, float],
    max_entities: int,
    max_links: int,
) -> Built:
    """`record` es la procedencia de la importación (sin `id`): cada elemento recibe una copia."""
    built = Built(warnings=list(parsed.warnings))
    for s in parsed.skipped:
        built.skip(s.row, s.reason)
    refs: dict[str, str] = {}
    for i, e in enumerate(parsed.entities):
        if e.ref in refs:
            built.skip(e.row, f"Referencia repetida en el fichero: {e.ref[:80]!r}")
            continue
        item = _entity(e, f"e{i}", catalog, record, built)
        if item is not None:
            refs[e.ref] = item["tmp_id"]
            built.entities.append(item)
    known = {e.ref for e in parsed.entities}
    orphaned = 0
    for n, lk in enumerate(parsed.links):
        if (lk.source not in refs or lk.target not in refs) and {lk.source, lk.target} <= known:
            orphaned += 1  # su extremo ya se contó como saltado: no se cuenta dos veces
            continue
        item = _link(lk, n, refs, record, built)
        if item is not None:
            built.links.append(item)
    if orphaned:
        built.warnings.append(
            f"Enlaces que no entran porque se saltó uno de sus extremos: {orphaned}"
        )
    if len(built.entities) > max_entities or len(built.links) > max_links:
        raise TooMany(len(built.entities), len(built.links))
    place_missing(built.entities, origin)
    for t, n in Counter(built.unknown_types).most_common(20):
        built.warnings.append(f"{n} entidades de tipo {t[:100]} entran como Desconocido")
    return built
