"""Operaciones `delete`, `move` y `restore` (F1.md §3.1). Ninguna fusiona."""

from typing import Any

from rastro_api.core.graph.model import parse_ts, ts
from rastro_api.core.graph.ops_entities import build_entity
from rastro_api.core.graph.ops_links import LINK_DEFAULTS, check_endpoints
from rastro_api.core.graph.state import GraphState, canonical_id
from rastro_api.core.graph.validate import Problem

Loc = tuple[str | int, ...]


def delete(st: GraphState, payload: dict[str, Any]) -> None:
    """Primero los enlaces pedidos; después cada entidad con todos sus enlaces. Un id repetido
    en la misma lista se ignora; uno que no existe hace inválida la operación."""
    seen: set[str] = set()
    for j, ref in enumerate(payload.get("link_ids", [])):
        lid = st.resolve(ref)
        if lid in seen:
            continue
        seen.add(lid)
        if st.link(lid) is None:
            raise Problem(("payload", "link_ids", j), "El enlace no existe", "not_found")
        st.drop_link(lid)
    for j, ref in enumerate(payload.get("entity_ids", [])):
        eid = st.resolve(ref)
        if eid in seen:
            continue
        seen.add(eid)
        if st.entity(eid) is None:
            raise Problem(("payload", "entity_ids", j), "La entidad no existe", "not_found")
        for link in st.links_of(eid):
            st.drop_link(link["id"])
        st.drop_entity(eid)


def move(st: GraphState, payload: dict[str, Any]) -> None:
    """Posiciones nuevas. No cambia `updated_at`: mover no cambia los datos de la entidad."""
    for j, pos in enumerate(payload["positions"]):
        eid = st.resolve(pos["id"])
        cur = st.entity(eid)
        if cur is None:
            raise Problem(("payload", "positions", j, "id"), "La entidad no existe", "not_found")
        x, y = float(pos["x"]), float(pos["y"])
        if (cur["x"], cur["y"]) != (x, y):
            st.put_entity({**cur, "x": x, "y": y}, cur)


def _provenance(st: GraphState, items: list[dict[str, Any]], loc: Loc) -> list[dict[str, Any]]:
    """Solo registros que ya existen en el grafo, con su contenido canónico (no el enviado)."""
    out: list[dict[str, Any]] = []
    for k, item in enumerate(items):
        record = st.provenance(canonical_id(str(item.get("id"))) or "")
        if record is None:
            raise Problem((*loc, k, "id"), "Procedencia desconocida", "unknown_provenance")
        if record not in out:
            out.append(record)
    return out


def _stamp(raw: str | None, default: str) -> str:
    return ts(parse_ts(raw)) if raw else default


def restore(st: GraphState, payload: dict[str, Any]) -> None:
    """Recrea con su id original lo que quitó un `delete` o una fusión. No fusiona: deshacer
    debe devolver el grafo a como estaba. 422 si el id ya existe."""
    for j, item in enumerate(payload.get("entities", [])):
        loc: Loc = ("payload", "entities", j)
        eid = canonical_id(item["id"])
        if eid is None or st.entity(eid) is not None or eid in st.snap.foreign:
            raise Problem((*loc, "id"), "La entidad ya existe", "already_exists")
        entity = build_entity(st, item, loc, eid)
        entity["created_by"] = item.get("created_by") or st.author
        entity["created_at"] = _stamp(item.get("created_at"), st.now)
        entity["provenance"] = _provenance(st, item.get("provenance", []), (*loc, "provenance"))
        st.put_entity(entity, None)
    for j, item in enumerate(payload.get("links", [])):
        loc = ("payload", "links", j)
        lid = canonical_id(item["id"])
        if lid is None or st.link(lid) is not None or lid in st.snap.foreign:
            raise Problem((*loc, "id"), "El enlace ya existe", "already_exists")
        source, target = st.resolve(item["source_id"]), st.resolve(item["target_id"])
        check_endpoints(st, source, target, loc)
        label = item.get("label", "")
        if st.find_link(source, target, label) is not None:
            raise Problem((*loc, "label"), "Ya hay un enlace igual", "duplicate_link")
        link = {
            "id": lid,
            "source_id": source,
            "target_id": target,
            **{k: item.get(k, v) for k, v in LINK_DEFAULTS.items()},
            "label": label,
            "count": item.get("count", 1),
            "manual": item.get("manual", True),
            "provenance": _provenance(st, item.get("provenance", []), (*loc, "provenance")),
        }
        st.put_link(link, None)
