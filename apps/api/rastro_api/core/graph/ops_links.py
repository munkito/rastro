"""Operaciones `add_links` y `update_link` (F1.md §3.1)."""

from typing import Any

from rastro_api.core.graph.merge import union_by_id
from rastro_api.core.graph.model import Link
from rastro_api.core.graph.state import GraphState
from rastro_api.core.graph.validate import Problem

MAX_LINK_COUNT = 1_000_000_000  # como `NewLink.count` y el tope del importador; la columna es int32
Loc = tuple[str | int, ...]
LINK_DEFAULTS: dict[str, Any] = {
    "label": "",
    "properties": {},
    "direction": "forward",
    "style": "solid",
    "thickness": 1,
    "color": None,
}


def check_endpoints(st: GraphState, source: str, target: str, loc: Loc) -> None:
    if st.entity(source) is None:
        raise Problem((*loc, "source_id"), "La entidad de origen no existe", "not_found")
    if st.entity(target) is None:
        raise Problem((*loc, "target_id"), "La entidad de destino no existe", "not_found")
    if source == target:
        raise Problem(
            (*loc, "target_id"), "Un enlace no puede unir una entidad consigo misma", "self_link"
        )


def add_links(st: GraphState, payload: dict[str, Any]) -> None:
    """Un enlace duplicado (mismo origen, destino y etiqueta) suma su `count` (1) al existente."""
    for j, item in enumerate(payload["links"]):
        loc: Loc = ("payload", "links", j)
        if item["tmp_id"] in st.tmp:
            raise Problem((*loc, "tmp_id"), "tmp_id repetido en la petición", "duplicate_tmp_id")
        source, target = st.resolve(item["source_id"]), st.resolve(item["target_id"])
        check_endpoints(st, source, target, loc)
        label = item.get("label", "")
        prov = union_by_id([], item.get("_provenance") or [])  # solo desde el worker (ADR 0004)
        # `_count` y `_manual`: solo al importar (F4a), para conservar los del fichero
        count = min(max(int(item.get("_count", 1)), 1), MAX_LINK_COUNT)
        existing = st.find_link(source, target, label)
        if existing is not None:
            updated = {
                **existing,
                "count": min(existing["count"] + count, MAX_LINK_COUNT),
                # sin propiedades nuevas, el mismo objeto: no se vuelven a medir (escaneo F8, F11)
                "properties": {**existing["properties"], **item["properties"]}
                if item.get("properties")
                else existing["properties"],
                "provenance": union_by_id(existing["provenance"], prov),
            }
            st.put_link(updated, existing)
            st.id_map(item["tmp_id"], existing["id"], merged=True)
            continue
        link: Link = {
            "id": st.new_id(),
            "source_id": source,
            "target_id": target,
            **{k: item.get(k, v) for k, v in LINK_DEFAULTS.items()},
            "label": label,
            "count": count,
            "manual": bool(item.get("_manual", not prov)),
            "provenance": prov,
        }
        st.put_link(link, None)
        st.id_map(item["tmp_id"], link["id"], merged=False)


def update_link(st: GraphState, payload: dict[str, Any]) -> None:
    lid = st.resolve(payload["id"])
    cur = st.link(lid)
    if cur is None:
        raise Problem(("payload", "id"), "El enlace no existe", "not_found")
    new = {**cur, **payload["set"]}
    if new["label"] != cur["label"]:
        other = st.find_link(cur["source_id"], cur["target_id"], new["label"])
        if other is not None:
            raise Problem(
                ("payload", "set", "label"),
                "Ya hay un enlace con ese origen, destino y etiqueta",
                "duplicate_link",
            )
    if new != cur:
        st.put_link(new, cur)
