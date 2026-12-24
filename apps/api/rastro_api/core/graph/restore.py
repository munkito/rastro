"""Operación `restore` (F1.md §3.1): recrea lo que quitó un `delete` o una fusión.

Solo sirve para deshacer y no puede falsear la autoría (F1-09). Por eso el servidor no se fía
del cuerpo: busca en el registro (`graph_ops.effects`) los estados que tuvo ese id en **este**
grafo y recrea uno de ellos.

- Entidades: los `before` de sus `entity_delete` (un borrado o una fusión que la absorbió).
- Enlaces: los `before` de sus `link_delete` y de los `link_upsert` que los cambiaron (al deshacer
  una fusión o un `count` sumado, el cliente borra el enlace y lo restaura a su estado anterior).

Los campos que envía el cliente solo sirven para elegir el estado: deben coincidir con uno
registrado (se toma el más reciente que coincida). Sin campos, el último estado registrado. Si no
hay ninguno, 422 `not_restorable`; si lo tachó la purga por retención (`"redacted": true`), 422
`purged`. `value_norm` se recalcula y `updated_at` es la hora actual: no
se comparan.
"""

from typing import Any

from rastro_api.core.graph.model import ENTITY_FIELDS, LINK_FIELDS, Entity, Link, parse_ts, ts
from rastro_api.core.graph.ops_entities import build_entity
from rastro_api.core.graph.ops_links import check_endpoints
from rastro_api.core.graph.state import GraphState, NeedMore, canonical_id
from rastro_api.core.graph.validate import Problem

Loc = tuple[str | int, ...]
_SKIP = frozenset({"id", "value_norm", "updated_at"})
ENTITY_KEYS = tuple(f for f in ENTITY_FIELDS if f not in _SKIP)
LINK_KEYS = tuple(f for f in LINK_FIELDS if f not in _SKIP)


def _same(st: GraphState, key: str, sent: Any, recorded: Any) -> bool:
    if key == "provenance":
        return [str(p.get("id")) for p in sent or []] == [p["id"] for p in recorded or []]
    if key == "created_at":
        return sent is not None and bool(ts(parse_ts(str(sent))) == recorded)
    if key in ("source_id", "target_id"):
        return bool(st.resolve(str(sent)) == recorded)
    if key in ("x", "y"):
        return sent is not None and float(sent) == float(recorded)
    return bool(sent == recorded)


def pick_state(
    st: GraphState, kind: str, rid: str, sent: dict[str, Any], loc: Loc
) -> dict[str, Any]:
    """El estado registrado más reciente de `rid` que coincide con lo que envía el cliente."""
    keys = [k for k in (ENTITY_KEYS if kind == "entity" else LINK_KEYS) if k in sent]
    recorded = st.recorded(kind, rid)
    if any(rec.get("redacted") for rec in recorded):
        # tachado por la purga de retención (F8-03): lo que tuvo ya no existe en el registro
        raise Problem((*loc, "id"), "Se purgó por retención: no se puede restaurar", "purged")
    for rec in recorded[::-1]:
        if all(_same(st, k, sent[k], rec.get(k)) for k in keys):
            return rec
    what = "La entidad" if kind == "entity" else "El enlace"
    raise Problem(
        (*loc, "id"), f"{what} no coincide con ningún estado de este grafo", "not_restorable"
    )


def _provenance(st: GraphState, items: list[dict[str, Any]], loc: Loc) -> list[dict[str, Any]]:
    """Con el contenido canónico de la tabla `provenance` del grafo."""
    out: list[dict[str, Any]] = []
    for k, item in enumerate(items):
        record = st.provenance(canonical_id(str(item.get("id"))) or "")
        if record is None:
            raise Problem((*loc, k, "id"), "Procedencia desconocida", "unknown_provenance")
        if record not in out:
            out.append(record)
    return out


def _load_all(st: GraphState, payload: dict[str, Any]) -> None:
    """Pide de una vez lo que van a necesitar los estados registrados (extremos de los enlaces y
    procedencia), para no repetir el lote una vez por elemento."""
    if st.snap.complete:
        return
    todo = [
        (kind, rid)
        for kind, key in (("entity", "entities"), ("link", "links"))
        for item in payload.get(key, [])
        if (rid := canonical_id(item["id"])) is not None and not _exists(st, kind, rid)
    ]
    # el historial de todo lo que falta, de una vez; nada del de lo que ya existe (escaneo F8, F15)
    missing = {rid for _, rid in todo if rid not in st.snap.records_loaded}
    if missing:
        raise NeedMore(records=missing)
    need = NeedMore()
    for kind, rid in todo:
        for state in st.recorded(kind, rid):
            need.provenance.update(str(p["id"]) for p in state.get("provenance", []))
            if kind == "link":
                need.entities.update((state["source_id"], state["target_id"]))
                need.links_of.add(state["source_id"])
    snap = st.snap
    need.provenance -= snap.provenance.keys() | snap.missing_provenance
    need.entities -= st.entities.keys() | st.gone_e | snap.missing_entities
    need.links_of -= st.complete_links
    if need.provenance or need.entities or need.links_of:
        raise need


def _exists(st: GraphState, kind: str, rid: str) -> bool:
    found = st.entity(rid) if kind == "entity" else st.link(rid)
    return found is not None or rid in st.snap.foreign


def _entity(st: GraphState, item: dict[str, Any], loc: Loc) -> Entity:
    eid = canonical_id(item["id"])
    if eid is not None and (st.entity(eid) is not None or eid in st.snap.foreign):
        raise Problem((*loc, "id"), "La entidad ya existe", "already_exists")
    state = pick_state(st, "entity", eid or "", item, loc)
    entity = build_entity(st, state, loc, state["id"])
    entity["created_by"] = state["created_by"]
    entity["created_at"] = state["created_at"]
    entity["provenance"] = _provenance(st, state.get("provenance", []), (*loc, "provenance"))
    return entity


def _link(st: GraphState, item: dict[str, Any], loc: Loc) -> Link:
    lid = canonical_id(item["id"])
    if lid is not None and (st.link(lid) is not None or lid in st.snap.foreign):
        raise Problem((*loc, "id"), "El enlace ya existe", "already_exists")
    state = pick_state(st, "link", lid or "", item, loc)
    source, target = state["source_id"], state["target_id"]
    check_endpoints(st, source, target, loc)
    if st.find_link(source, target, state["label"]) is not None:
        raise Problem((*loc, "label"), "Ya hay un enlace igual", "duplicate_link")
    return {
        **{k: state[k] for k in LINK_FIELDS},
        "provenance": _provenance(st, state.get("provenance", []), (*loc, "provenance")),
    }


def restore(st: GraphState, payload: dict[str, Any]) -> None:
    """No fusiona: deshacer debe devolver el grafo a como estaba. 422 si el id ya existe."""
    _load_all(st, payload)
    for j, item in enumerate(payload.get("entities", [])):
        st.put_entity(_entity(st, item, ("payload", "entities", j)), None)
    for j, item in enumerate(payload.get("links", [])):
        st.put_link(_link(st, item, ("payload", "links", j)), None)
