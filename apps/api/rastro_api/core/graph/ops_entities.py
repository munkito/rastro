"""Operaciones `add_entities` y `update_entity` (F1.md §3.1). Son las que pueden fusionar."""

from typing import Any

from rastro_api.core.graph.merge import merge, pick_target, reassign_links, union_by_id
from rastro_api.core.graph.model import Entity
from rastro_api.core.graph.state import GraphState
from rastro_api.core.graph.typeinfo import TypeInfo, type_info
from rastro_api.core.graph.validate import (
    Problem,
    check_properties,
    check_property_limits,
    check_value,
)

Loc = tuple[str | int, ...]
SIMPLE_FIELDS = ("display_overrides", "weight", "bookmark", "note", "overlays", "pinned")


def _info(st: GraphState, type_id: str, loc: Loc) -> TypeInfo:
    info = type_info(st.catalog, type_id)
    if info is None:
        raise Problem(loc, "El tipo no existe en el catálogo", "unknown_type")
    return info


def check_overlays(st: GraphState, overlays: list[dict[str, Any]], loc: Loc) -> None:
    """Un overlay `image` solo admite un id de icono del catálogo, nunca una URL."""
    for k, overlay in enumerate(overlays):
        if overlay["kind"] == "image" and st.catalog.get(overlay["value"]) is None:
            raise Problem((*loc, k, "value"), "El icono no existe en el catálogo", "unknown_icon")


def build_entity(st: GraphState, item: dict[str, Any], loc: Loc, eid: str) -> Entity:
    """Entidad completa a partir de un alta (`add_entities`) o una restauración."""
    info = _info(st, item["type_id"], (*loc, "type_id"))
    try:
        norm = check_value(info, item["value"])
        props = check_properties(info, item.get("properties") or {}, norm)
    except Problem as exc:
        raise exc.under(*loc) from None
    overlays = item.get("overlays") or []
    check_overlays(st, overlays, (*loc, "overlays"))
    return {
        "id": eid,
        "type_id": item["type_id"],
        "value": item["value"],
        "value_norm": norm,
        "properties": props,
        "display_overrides": item.get("display_overrides") or {},
        "weight": item.get("weight", 0),
        "bookmark": item.get("bookmark"),
        "note": item.get("note", ""),
        "overlays": overlays,
        "pinned": item.get("pinned", False),
        "x": float(item.get("x", 0.0)),
        "y": float(item.get("y", 0.0)),
        "created_by": st.author,
        "created_at": st.now,
        "updated_at": st.now,
        # solo el worker la pone (`_provenance`): la API rechaza campos que no están en el esquema
        "provenance": union_by_id([], item.get("_provenance") or []),
    }


def _merge_into(st: GraphState, target: Entity, incoming: Entity, loc: Loc) -> Entity:
    try:
        result = merge(target, incoming, st.catalog, author=st.author, append_only=st.append_only)
        # cada alta cabe sola, pero la suma también (escaneo F8, F2); si no añade nada, no se mide
        if result.entity["properties"] != target["properties"]:
            check_property_limits(result.entity["properties"])
    except Problem as exc:
        raise exc.under(*loc) from None
    st.record_history(target["id"], result.history)
    return result.entity


def _changed(a: Entity, b: Entity) -> bool:
    return {**a, "updated_at": None} != {**b, "updated_at": None}


def add_entities(st: GraphState, payload: dict[str, Any]) -> None:
    """Reglas 1 a 5 y 7: cada alta se funde con una existente (o anterior del lote) si procede."""
    for j, item in enumerate(payload["entities"]):
        loc: Loc = ("payload", "entities", j)
        if item["tmp_id"] in st.tmp:
            raise Problem((*loc, "tmp_id"), "tmp_id repetido en la petición", "duplicate_tmp_id")
        incoming = build_entity(st, item, loc, st.new_id())
        cands = st.candidates(incoming["value_norm"])
        target = pick_target(st.catalog, incoming, cands, append_only=st.append_only)
        if target is None:
            st.put_entity(incoming, None)
            st.id_map(item["tmp_id"], incoming["id"], merged=False)
            continue
        merged = _merge_into(st, target, incoming, loc)
        if _changed(merged, target):
            st.put_entity(merged, target)
        st.id_map(item["tmp_id"], target["id"], merged=True)


def update_entity(st: GraphState, payload: dict[str, Any]) -> None:
    """Cambiar `value` o `type_id` puede fusionar la entidad con otra existente (regla 6)."""
    eid = st.resolve(payload["id"])
    cur = st.entity(eid)
    if cur is None:
        raise Problem(("payload", "id"), "La entidad no existe", "not_found")
    changes = payload["set"]
    loc: Loc = ("payload", "set")
    type_id = changes.get("type_id", cur["type_id"])
    info = _info(st, type_id, (*loc, "type_id"))
    if changes.keys() & {"value", "type_id", "properties"}:
        try:
            norm = check_value(info, changes.get("value", cur["value"]))
            props = check_properties(info, changes.get("properties", cur["properties"]), norm)
        except Problem as exc:
            if exc.loc == ("value",) and "value" not in changes:
                exc = Problem(("type_id",), exc.msg, exc.kind)
            raise exc.under(*loc) from None
    else:
        # sin cambios de valor, tipo ni propiedades no se revalidan (escaneo F8, F25)
        norm, props = cur["value_norm"], cur["properties"]
    new = {
        **cur,
        "type_id": type_id,
        "value": changes.get("value", cur["value"]),
        "value_norm": norm,
        "properties": props,
        "updated_at": st.now,
    }
    for name in SIMPLE_FIELDS:
        if name in changes:
            new[name] = changes[name]
    check_overlays(st, new["overlays"], (*loc, "overlays"))
    if not _changed(new, cur):
        return
    if norm != cur["value_norm"] or type_id != cur["type_id"]:
        others = [c for c in st.candidates(norm) if c["id"] != eid]
        target = pick_target(st.catalog, new, others, append_only=st.append_only)
        if target is not None:
            _absorb(st, cur, new, target, loc)
            return
    st.put_entity(new, cur)


def _absorb(st: GraphState, cur: Entity, new: Entity, target: Entity, loc: Loc) -> None:
    """`cur` (ya editada como `new`) se funde en `target`, que conserva su id."""
    merged = _merge_into(st, target, new, loc)
    plan = reassign_links(
        cur["id"], target["id"], st.links_of(cur["id"]), st.links_of(target["id"])
    )
    for link in plan.deletes:
        st.drop_link(link["id"])
    for link, before in plan.upserts:
        st.put_link(link, before)
    st.drop_entity(cur["id"])
    st.put_entity(merged, target)
    st.id_map(cur["id"], target["id"], merged=True)
