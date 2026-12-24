"""Fusión de entidades: función pura y determinista, solo en el servidor (ADR 0002).

Reglas en docs/api/F1.md §4. Nada aquí toca la BD ni genera ids o fechas: lo que cambia entre
ejecuciones (ids nuevos, `now`) lo pone quien llama, así el mismo orden de entrada da siempre el
mismo resultado.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from rastro_api.core.graph.model import (
    MAX_NOTE_CHARS,
    MAX_OVERLAYS,
    MAX_PROVENANCE_PER_OBJECT,
    NOTE_SEPARATOR,
    Entity,
    Link,
    link_key,
)
from rastro_api.core.graph.typeinfo import CatalogLike, most_specific, same_lineage, type_info
from rastro_api.core.graph.validate import Problem


@dataclass(frozen=True)
class MergeResult:
    entity: Entity
    # (propiedad, valor anterior) de cada `loose` sustituida: va a `entity_history`.
    history: list[tuple[str, Any]] = field(default_factory=list)


@dataclass
class LinkPlan:
    """Cambios de enlaces al absorber una entidad: `(enlace nuevo, antes)` y enlaces borrados."""

    upserts: list[tuple[Link, Link]] = field(default_factory=list)
    deletes: list[Link] = field(default_factory=list)


def _strict_conflict(catalog: CatalogLike, a: Entity, b: Entity) -> bool:
    info = type_info(catalog, most_specific(catalog, a["type_id"], b["type_id"]))
    if info is None:
        return True
    pa, pb = a["properties"], b["properties"]
    return any(
        info.matching(name) == "strict" and pa[name] != pb[name]
        for name in pa.keys() & pb.keys()
        if pa[name] is not None and pb[name] is not None
    )


def can_merge(catalog: CatalogLike, existing: Entity, incoming: Entity) -> bool:
    """Reglas 1 y 2: mismo `value_norm`, misma línea de herencia y sin conflicto `strict`."""
    return (
        existing["value_norm"] == incoming["value_norm"]
        and same_lineage(catalog, existing["type_id"], incoming["type_id"])
        and not _strict_conflict(catalog, existing, incoming)
    )


def _personal(catalog: CatalogLike, type_id: str) -> bool:
    return (catalog.get(type_id) or {}).get("category") == "personal"


def hides_personal(catalog: CatalogLike, existing: Entity, incoming: Entity) -> bool:
    """Con `append_only` el tipo no cambia: una entrante de un tipo personal más específico que
    la existente (un `Document` sobre un `File`) quedaría con el tipo no personal y sus datos
    no se purgarían por retención (pista del escaneo de F8). Esa no se funde."""
    a, b = existing["type_id"], incoming["type_id"]
    return (
        a != b and catalog.is_ancestor(a, b) and _personal(catalog, b) and not _personal(catalog, a)
    )


def pick_target(
    catalog: CatalogLike,
    incoming: Entity,
    candidates: Iterable[Entity],
    *,
    append_only: bool = False,
) -> Entity | None:
    """La primera candidata (en el orden dado) con la que se puede fusionar. Con `append_only`
    (agente), nunca una en la que la entrante perdería su tipo personal (`hides_personal`)."""
    return next(
        (
            c
            for c in candidates
            if can_merge(catalog, c, incoming)
            and not (append_only and hides_personal(catalog, c, incoming))
        ),
        None,
    )


def merge_note(existing: str, incoming: str, author: str) -> str:
    """Regla 5: se concatenan con el separador y el autor; no se repite una nota ya añadida."""
    if not incoming or incoming == existing:
        return existing
    if not existing:
        return incoming
    added = f"{NOTE_SEPARATOR}{author}: {incoming}"
    if existing.endswith(added):
        return existing
    out = existing + added
    if len(out) > MAX_NOTE_CHARS:
        raise Problem(("note",), "La nota fusionada pasa de 100000 caracteres", "note_too_long")
    return out


def union_by_id(a: list[dict[str, Any]], b: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Procedencia acumulada sin duplicados, en orden de llegada y con tope (las últimas).

    Si `b` no añade nada, devuelve `a` misma: copiarla (hasta 1.000) en cada alta repetida de un
    enlace o una entidad era el coste de cada elemento del lote (pista del escaneo de F8)."""
    if not b and len(a) <= MAX_PROVENANCE_PER_OBJECT:
        return a
    out = list(a)
    seen = {p["id"] for p in a}
    for p in b:
        if p["id"] not in seen:
            seen.add(p["id"])
            out.append(p)
    if len(out) == len(a) <= MAX_PROVENANCE_PER_OBJECT:
        return a
    return out[-MAX_PROVENANCE_PER_OBJECT:]


def _overlays(a: list[dict[str, Any]], b: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = list(a)
    out.extend(o for o in b if o not in a)
    return out[:MAX_OVERLAYS]


def merge(
    existing: Entity,
    incoming: Entity,
    catalog: CatalogLike,
    *,
    author: str,
    append_only: bool = False,
) -> MergeResult:
    """Funde `incoming` en `existing` (reglas 3 a 5). Supone `can_merge(existing, incoming)`.

    `append_only` (escrituras del agente, docs/api/F7-mcp.md §4.9): nunca cambia el tipo ni un
    valor de propiedad que ya tenga la entidad; solo rellena las propiedades que le faltan."""
    type_id = (
        existing["type_id"]
        if append_only
        else most_specific(catalog, existing["type_id"], incoming["type_id"])
    )
    info = type_info(catalog, type_id)
    props = dict(existing["properties"])
    history: list[tuple[str, Any]] = []
    for name, value in incoming["properties"].items():
        old = props.get(name)
        if append_only and old is not None:
            continue
        if old is not None and old != value:
            history.append((name, old))  # solo `loose`: un `strict` distinto impide fusionar
        props[name] = value
    if info is not None:
        props[info.value_property] = existing["value_norm"]
    history = [(n, v) for n, v in history if not info or n != info.value_property]
    entity = {
        **existing,
        "type_id": type_id,
        "properties": props,
        "display_overrides": {**existing["display_overrides"], **incoming["display_overrides"]},
        "weight": max(existing["weight"], incoming["weight"]),
        "bookmark": incoming["bookmark"]
        if incoming["bookmark"] is not None
        else existing["bookmark"],
        "note": merge_note(existing["note"], incoming["note"], author),
        "overlays": _overlays(existing["overlays"], incoming["overlays"]),
        "pinned": existing["pinned"] or incoming["pinned"],
        "updated_at": max(existing["updated_at"], incoming["updated_at"]),
        "provenance": union_by_id(existing["provenance"], incoming["provenance"]),
    }
    return MergeResult(entity, history)


def merge_links(survivor: Link, absorbed: Link) -> Link:
    """Dos enlaces con el mismo origen, destino y etiqueta: se suman los `count`."""
    return {
        **survivor,
        "count": survivor["count"] + absorbed["count"],
        "properties": {**survivor["properties"], **absorbed["properties"]},
        "manual": survivor["manual"] or absorbed["manual"],
        "provenance": union_by_id(survivor["provenance"], absorbed["provenance"]),
    }


def reassign_links(
    absorbed_id: str, survivor_id: str, absorbed_links: list[Link], survivor_links: list[Link]
) -> LinkPlan:
    """Regla 6: los enlaces de la absorbida pasan a la superviviente. Los duplicados se funden
    sumando `count` y los que quedarían de una entidad consigo misma se eliminan."""
    plan = LinkPlan()
    by_key: dict[tuple[str, str, str], tuple[Link, Link]] = {}  # clave -> (actual, antes)
    for link in sorted(survivor_links, key=lambda lk: lk["id"]):
        if absorbed_id not in (link["source_id"], link["target_id"]):
            by_key[link_key(link)] = (link, link)
    seen: set[str] = set()
    for link in sorted(absorbed_links, key=lambda lk: lk["id"]):
        if link["id"] in seen:
            continue
        seen.add(link["id"])
        swap = {absorbed_id: survivor_id}
        moved = {
            **link,
            "source_id": swap.get(link["source_id"], link["source_id"]),
            "target_id": swap.get(link["target_id"], link["target_id"]),
        }
        if moved["source_id"] == moved["target_id"]:
            plan.deletes.append(link)
            continue
        key = link_key(moved)
        if key in by_key:
            current, before = by_key[key]
            by_key[key] = (merge_links(current, link), before)
            plan.deletes.append(link)
        else:
            by_key[key] = (moved, link)
    plan.upserts = [(cur, before) for cur, before in by_key.values() if cur is not before]
    return plan
