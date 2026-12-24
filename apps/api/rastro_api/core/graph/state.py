"""Estado de trabajo de un lote de operaciones: puro, en memoria y sin BD.

El motor (`ops.py`) carga de la BD solo lo que el lote necesita (`Snapshot`) y ejecuta las
operaciones sobre un `GraphState`. Si una operación necesita algo que no se cargó, se lanza
`NeedMore`: el motor lo carga y repite el lote desde el principio con un estado nuevo. Como las
operaciones son deterministas, la repetición da el mismo resultado.

Cada cambio se apunta como `effect` (F1.md §3.2). Dentro de una misma operación, varios cambios
de la misma entidad o enlace se agrupan en un solo `upsert` cuyo `before` es el estado previo a la
operación, para que la inversa sea sencilla.
"""

import uuid
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

from rastro_api.core.graph.model import Effect, Entity, Link, link_key
from rastro_api.core.graph.typeinfo import CatalogLike
from rastro_api.core.graph.validate import charge_candidates, check_entity_size, check_link_size


class NeedMore(Exception):
    """No es un error: el lote necesita más datos de la BD."""

    def __init__(
        self,
        *,
        entities: Iterable[str] = (),
        norms: Iterable[str] = (),
        links_of: Iterable[str] = (),
        links: Iterable[str] = (),
        provenance: Iterable[str] = (),
        records: Iterable[str] = (),
    ) -> None:
        super().__init__("need more data")
        self.entities = set(entities)
        self.norms = set(norms)
        self.links_of = set(links_of)
        self.links = set(links)
        self.provenance = set(provenance)
        self.records = set(records)


@dataclass
class Snapshot:
    """Lo leído de la BD para un lote. Solo crece entre repeticiones."""

    entities: dict[str, Entity] = field(default_factory=dict)
    links: dict[str, Link] = field(default_factory=dict)
    missing_entities: set[str] = field(default_factory=set)
    missing_links: set[str] = field(default_factory=set)
    norms: set[str] = field(default_factory=set)  # value_norm con todas sus entidades cargadas
    links_of: set[str] = field(default_factory=set)  # entidades con todos sus enlaces cargados
    provenance: dict[str, dict[str, Any]] = field(default_factory=dict)
    missing_provenance: set[str] = field(default_factory=set)
    foreign: set[str] = field(default_factory=set)  # ids de otro grafo: no se pueden reutilizar
    # Estados registrados en `graph_ops` de entidades y enlaces que ya no existen (para
    # `restore`), del más antiguo al más reciente: clave ("entity" | "link", id).
    records: dict[tuple[str, str], list[dict[str, Any]]] = field(default_factory=dict)
    records_loaded: set[str] = field(default_factory=set)
    entity_count: int = 0
    link_count: int = 0
    # True: el snapshot es el grafo entero (pruebas puras); lo que no está, no existe.
    complete: bool = False


def canonical_id(ref: str) -> str | None:
    try:
        return str(uuid.UUID(ref))
    except (ValueError, AttributeError, TypeError):
        return None


class GraphState:
    def __init__(
        self,
        snap: Snapshot,
        catalog: CatalogLike,
        *,
        author: str,
        now: str,
        new_id: Callable[[], str],
        append_only: bool = False,
    ) -> None:
        self.snap = snap
        # fusiones que solo añaden (autor `agent`): ver `merge.merge`
        self.append_only = append_only
        self.catalog = catalog
        self.author = author
        self.now = now
        self.new_id = new_id
        self.entities: dict[str, Entity] = dict(snap.entities)
        self.links: dict[str, Link] = dict(snap.links)
        self.gone_e: set[str] = set()
        self.gone_l: set[str] = set()
        self.complete_links: set[str] = set(snap.links_of)
        self.order: dict[str, int] = {}
        self.by_norm: dict[str, set[str]] = defaultdict(set)
        self.by_end: dict[str, set[str]] = defaultdict(set)
        self.by_key: dict[tuple[str, str, str], str] = {}
        for e in self.entities.values():
            self.by_norm[e["value_norm"]].add(e["id"])
        for lk in self.links.values():
            self._index_link(lk)
        self.tmp: dict[str, str] = {}
        self.history: list[tuple[int, str, str, Any]] = []
        self.entity_delta = 0
        self.link_delta = 0
        self.op_index = 0
        self.effects: list[Effect] = []
        self._up_e: dict[str, Effect] = {}
        self._mv_e: dict[str, Effect] = {}
        self._up_l: dict[str, Effect] = {}
        self.batch_records: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)

    # --- operación en curso ------------------------------------------------------------------

    def begin(self, op_index: int) -> None:
        self.op_index = op_index
        self.effects = []
        self._up_e = {}
        self._mv_e = {}
        self._up_l = {}

    def resolve(self, ref: str) -> str:
        """Un id provisional de una operación anterior del mismo lote, o un id real."""
        if ref in self.tmp:
            return self.tmp[ref]
        return canonical_id(ref) or ref

    # --- lectura ---------------------------------------------------------------------------

    def entity(self, eid: str) -> Entity | None:
        if eid in self.entities:
            return self.entities[eid]
        if eid in self.gone_e or eid in self.snap.missing_entities or canonical_id(eid) != eid:
            return None
        if self.snap.complete:
            return None
        raise NeedMore(entities={eid})

    def link(self, lid: str) -> Link | None:
        if lid in self.links:
            return self.links[lid]
        if lid in self.gone_l or lid in self.snap.missing_links or canonical_id(lid) != lid:
            return None
        if self.snap.complete:
            return None
        raise NeedMore(links={lid})

    def candidates(self, norm: str) -> list[Entity]:
        """Entidades vivas con ese `value_norm`, de la más antigua a la más reciente."""
        if norm not in self.snap.norms and not self.snap.complete:
            raise NeedMore(norms={norm})
        found = [self.entities[i] for i in self.by_norm.get(norm, ())]
        # quien llama las recorre todas si no se funde: cuenta en el presupuesto (validate)
        charge_candidates(len(found))
        return sorted(found, key=lambda e: (e["created_at"], self.order.get(e["id"], 0), e["id"]))

    def links_of(self, eid: str) -> list[Link]:
        if eid not in self.complete_links and not self.snap.complete:
            raise NeedMore(links_of={eid})
        return sorted((self.links[i] for i in self.by_end.get(eid, ())), key=lambda lk: lk["id"])

    def find_link(self, source: str, target: str, label: str) -> Link | None:
        # solo exige que estén cargados: ordenarlos en cada alta era cuadrático (escaneo F8, F4)
        if source not in self.complete_links and not self.snap.complete:
            raise NeedMore(links_of={source})
        lid = self.by_key.get((source, target, label))
        return self.links[lid] if lid else None

    def provenance(self, pid: str) -> dict[str, Any] | None:
        if pid in self.snap.provenance:
            return self.snap.provenance[pid]
        if pid in self.snap.missing_provenance or canonical_id(pid) != pid or self.snap.complete:
            return None
        raise NeedMore(provenance={pid})

    def recorded(self, kind: str, rid: str) -> list[dict[str, Any]]:
        """Estados que tuvo la entidad o el enlace según el registro (y las operaciones anteriores
        del lote), del más antiguo al más reciente. Vacío si nunca existió en este grafo."""
        if canonical_id(rid) != rid:
            return []
        if rid not in self.snap.records_loaded and not self.snap.complete:
            raise NeedMore(records={rid})
        return [*self.snap.records.get((kind, rid), ()), *self.batch_records.get((kind, rid), ())]

    # --- escritura -------------------------------------------------------------------------

    def put_entity(self, new: Entity, before: Entity | None) -> None:
        eid = new["id"]
        old = self.entities.get(eid)
        check_entity_size(new, old)
        if old is not None:
            self.by_norm[old["value_norm"]].discard(eid)
        else:
            self.entity_delta += 1
            self.gone_e.discard(eid)
            self.complete_links.add(eid)  # nueva o restaurada: no tiene enlaces en la BD
            self.order[eid] = len(self.order) + 1
        self.entities[eid] = new
        self.by_norm[new["value_norm"]].add(eid)
        if eid in self._up_e:
            self._up_e[eid]["entity"] = new
        else:
            fx = {"kind": "entity_upsert", "entity": new, "before": before}
            self._up_e[eid] = fx
            self.effects.append(fx)

    def move_entity(self, eid: str, x: float, y: float) -> None:
        """Solo la posición: un `entity_move` con la de antes, no la entidad entera (F1.md §3.2).
        Mover 50.000 entidades registra ≈ 5 MiB en vez de ≈ 45 MiB."""
        cur = self.entities[eid]
        new = {**cur, "x": x, "y": y}
        self.entities[eid] = new
        if eid in self._up_e:  # creada o cambiada en esta misma operación: va en su upsert
            self._up_e[eid]["entity"] = new
        elif eid in self._mv_e:
            self._mv_e[eid].update(x=x, y=y)
        else:
            fx = {"kind": "entity_move", "id": eid, "x": x, "y": y}
            fx["before"] = {"x": cur["x"], "y": cur["y"]}
            self._mv_e[eid] = fx
            self.effects.append(fx)

    def drop_entity(self, eid: str) -> None:
        old = self.entities.pop(eid)
        self.by_norm[old["value_norm"]].discard(eid)
        self.gone_e.add(eid)
        self.batch_records[("entity", eid)].append(old)
        self.entity_delta -= 1
        self.effects.append({"kind": "entity_delete", "id": eid, "before": old})

    def put_link(self, new: Link, before: Link | None) -> None:
        lid = new["id"]
        old = self.links.get(lid)
        check_link_size(new, old)
        if old is not None:
            self._unindex_link(old)
        else:
            self.link_delta += 1
            self.gone_l.discard(lid)
        self.links[lid] = new
        self._index_link(new)
        if lid in self._up_l:
            self._up_l[lid]["link"] = new
        else:
            fx = {"kind": "link_upsert", "link": new, "before": before}
            if before is not None:
                self.batch_records[("link", lid)].append(before)
            self._up_l[lid] = fx
            self.effects.append(fx)

    def drop_link(self, lid: str) -> None:
        old = self.links.pop(lid)
        self._unindex_link(old)
        self.gone_l.add(lid)
        self.batch_records[("link", lid)].append(old)
        self.link_delta -= 1
        self._up_l.pop(lid, None)
        self.effects.append({"kind": "link_delete", "id": lid, "before": old})

    def id_map(self, tmp_id: str, real_id: str, merged: bool) -> None:
        self.tmp[tmp_id] = real_id
        self.effects.append({"kind": "id_map", "tmp_id": tmp_id, "id": real_id, "merged": merged})

    def record_history(self, entity_id: str, changes: list[tuple[str, Any]]) -> None:
        self.history.extend((self.op_index, entity_id, name, old) for name, old in changes)

    def _index_link(self, lk: Link) -> None:
        self.by_end[lk["source_id"]].add(lk["id"])
        self.by_end[lk["target_id"]].add(lk["id"])
        self.by_key[link_key(lk)] = lk["id"]

    def _unindex_link(self, lk: Link) -> None:
        self.by_end[lk["source_id"]].discard(lk["id"])
        self.by_end[lk["target_id"]].discard(lk["id"])
        if self.by_key.get(link_key(lk)) == lk["id"]:
            del self.by_key[link_key(lk)]
