"""Primera carga de un lote: lo que sus operaciones van a necesitar, deducido del `payload`.

Es una optimización: si falta algo, el estado lanza `NeedMore` y se carga después. Con esta
primera carga, un `add_entities` de 5.000 altas busca sus candidatas en una sola consulta.
"""

from collections.abc import Sequence

from rastro_api.core.graph.normalize import normalize
from rastro_api.core.graph.runner import IndexedOp
from rastro_api.core.graph.state import NeedMore
from rastro_api.core.graph.typeinfo import CatalogLike, type_info


def _norm(catalog: CatalogLike, type_id: str, value: str) -> str | None:
    info = type_info(catalog, type_id)
    return normalize(info.normalizer, value) if info else None


def first_need(ops: Sequence[IndexedOp], catalog: CatalogLike) -> NeedMore:
    need = NeedMore()
    for op in ops:
        p = op.payload
        if op.type == "add_entities":
            need.norms.update(
                n for e in p["entities"] if (n := _norm(catalog, e["type_id"], e["value"]))
            )
        elif op.type == "update_entity":
            need.entities.add(p["id"])
            need.links_of.add(p["id"])
            changes = p["set"]
            if "value" in changes and "type_id" in changes:
                n = _norm(catalog, changes["type_id"], changes["value"])
                need.norms.update([n] if n else [])
        elif op.type == "delete":
            need.entities.update(p.get("entity_ids", []))
            need.links_of.update(p.get("entity_ids", []))
            need.links.update(p.get("link_ids", []))
        elif op.type == "add_links":
            for lk in p["links"]:
                need.entities.update((lk["source_id"], lk["target_id"]))
                need.links_of.add(lk["source_id"])
        elif op.type == "update_link":
            need.links.add(p["id"])
        elif op.type == "move":
            need.entities.update(pos["id"] for pos in p["positions"])
        elif op.type == "restore":
            for e in p.get("entities", []):
                need.entities.add(e["id"])
                need.provenance.update(str(x.get("id")) for x in e.get("provenance", []))
            for lk in p.get("links", []):
                need.links.add(lk["id"])
                need.entities.update((lk["source_id"], lk["target_id"]))
                need.links_of.add(lk["source_id"])
                need.provenance.update(str(x.get("id")) for x in lk.get("provenance", []))
    return need
