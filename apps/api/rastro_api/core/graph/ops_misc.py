"""Operaciones `delete` y `move` (F1.md §3.1). Ninguna fusiona. `restore` está en `restore.py`."""

from typing import Any

from rastro_api.core.graph.state import GraphState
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
