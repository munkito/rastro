"""Lectura y escritura de `entities` y `links` en la BD.

`apply_effects` es el **único** camino de escritura de esas tablas: el motor escribe aplicando
los `effects` que acaba de calcular, igual que haría quien reconstruye el grafo desde el registro
(F1-09).
"""

import hashlib
import uuid
from collections.abc import Iterable
from typing import Any, cast

from sqlalchemy import Row, Table, Text, any_, bindparam, delete, func, or_, select
from sqlalchemy.dialects.postgresql import ARRAY, UUID, insert
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.graph import oplog
from rastro_api.core.graph.model import (
    ENTITY_FIELDS,
    LINK_FIELDS,
    Effect,
    Entity,
    Link,
    parse_ts,
    ts,
)
from rastro_api.core.graph.state import NeedMore, Snapshot, canonical_id
from rastro_api.db.graph_models import Entity as EntityRow
from rastro_api.db.graph_models import Link as LinkRow
from rastro_api.db.graph_models import Provenance

E = cast(Table, EntityRow.__table__)
L = cast(Table, LinkRow.__table__)
P = cast(Table, Provenance.__table__)


def norm_hash(norm: str) -> str:
    """Igual que `md5(value_norm)` del índice `ix_entities_graph_norm`."""
    return hashlib.md5(norm.encode(), usedforsecurity=False).hexdigest()


def entity_from_row(row: Row[Any]) -> Entity:
    m = row._mapping
    return {
        **{k: m[k] for k in ENTITY_FIELDS},
        "id": str(m["id"]),
        "created_at": ts(m["created_at"]),
        "updated_at": ts(m["updated_at"]),
    }


def link_from_row(row: Row[Any]) -> Link:
    m = row._mapping
    return {
        **{k: m[k] for k in LINK_FIELDS},
        "id": str(m["id"]),
        "source_id": str(m["source_id"]),
        "target_id": str(m["target_id"]),
    }


def provenance_from_row(row: Row[Any]) -> dict[str, Any]:
    m = row._mapping
    out = {k: m[k] for k in m if k not in ("graph_id", "subject_kind", "subject_id")}
    for k in ("id", "run_id", "input_entity_id"):
        out[k] = str(out[k]) if out[k] is not None else None
    out["executed_at"] = ts(out["executed_at"])
    return out


def _any(col: Any, values: list[Any], *, text: bool = False) -> Any:
    """`col = ANY($1)` con un solo parámetro de array (un IN con 50.000 ids no cabe)."""
    kind = ARRAY(Text) if text else ARRAY(UUID(as_uuid=True))
    return col == any_(bindparam(None, values, type_=kind))


def _uuids(ids: Iterable[str]) -> list[uuid.UUID]:
    return [uuid.UUID(i) for i in {canonical_id(i) for i in ids} if i is not None]


async def counts(db: AsyncSession, graph_id: uuid.UUID) -> tuple[int, int]:
    n_e = await db.scalar(select(func.count()).select_from(E).where(E.c.graph_id == graph_id))
    n_l = await db.scalar(select(func.count()).select_from(L).where(L.c.graph_id == graph_id))
    return int(n_e or 0), int(n_l or 0)


async def fill(db: AsyncSession, graph_id: uuid.UUID, snap: Snapshot, need: NeedMore) -> None:
    """Carga en `snap` lo que pide `need` (en pocas consultas, una por clase de dato)."""
    ids = _uuids(need.entities - snap.entities.keys() - snap.missing_entities)
    if ids:
        # Sin filtrar por grafo: un id de otro grafo cuenta como existente para `restore`
        # (no se puede reutilizar) y como inexistente para todo lo demás.
        rows = (await db.execute(select(E).where(_any(E.c.id, ids)))).all()
        found = set()
        for row in rows:
            found.add(str(row.id))
            if row.graph_id == graph_id:
                snap.entities.setdefault(str(row.id), entity_from_row(row))
            else:
                snap.missing_entities.add(str(row.id))
                snap.foreign.add(str(row.id))
        snap.missing_entities.update(str(i) for i in ids if str(i) not in found)
    norms = need.norms - snap.norms
    if norms:
        stmt = select(E).where(
            E.c.graph_id == graph_id,
            _any(func.md5(E.c.value_norm), [norm_hash(n) for n in norms], text=True),
            _any(E.c.value_norm, list(norms), text=True),
        )
        for row in (await db.execute(stmt)).all():
            snap.entities.setdefault(str(row.id), entity_from_row(row))
        snap.norms |= norms
    owners = _uuids(need.links_of - snap.links_of)
    if owners:
        stmt = select(L).where(
            L.c.graph_id == graph_id, or_(_any(L.c.source_id, owners), _any(L.c.target_id, owners))
        )
        for row in (await db.execute(stmt)).all():
            snap.links.setdefault(str(row.id), link_from_row(row))
        snap.links_of |= {str(i) for i in owners}
    await _fill_links(db, graph_id, snap, need)
    await _fill_provenance(db, graph_id, snap, need)
    await _fill_records(db, graph_id, snap, need)


async def _fill_records(
    db: AsyncSession, graph_id: uuid.UUID, snap: Snapshot, need: NeedMore
) -> None:
    ids = sorted({i for i in map(canonical_id, need.records) if i} - snap.records_loaded)
    for kind, rid, state in await oplog.recorded_states(db, graph_id, ids):
        snap.records.setdefault((kind, rid), []).append(state)
    snap.records_loaded.update(ids)


async def _fill_links(
    db: AsyncSession, graph_id: uuid.UUID, snap: Snapshot, need: NeedMore
) -> None:
    ids = _uuids(need.links - snap.links.keys() - snap.missing_links)
    if not ids:
        return
    found = set()
    for row in (await db.execute(select(L).where(_any(L.c.id, ids)))).all():
        found.add(str(row.id))
        if row.graph_id == graph_id:
            snap.links.setdefault(str(row.id), link_from_row(row))
        else:
            snap.missing_links.add(str(row.id))
            snap.foreign.add(str(row.id))
    snap.missing_links.update(str(i) for i in ids if str(i) not in found)


async def _fill_provenance(
    db: AsyncSession, graph_id: uuid.UUID, snap: Snapshot, need: NeedMore
) -> None:
    ids = _uuids(need.provenance - snap.provenance.keys() - snap.missing_provenance)
    if not ids:
        return
    stmt = select(P).where(P.c.graph_id == graph_id, _any(P.c.id, ids))
    for row in (await db.execute(stmt)).all():
        snap.provenance[str(row.id)] = provenance_from_row(row)
    snap.missing_provenance.update(str(i) for i in ids if str(i) not in snap.provenance)


def _entity_values(graph_id: uuid.UUID, e: Entity) -> dict[str, Any]:
    return {
        **{k: e[k] for k in ENTITY_FIELDS},
        "id": uuid.UUID(e["id"]),
        "graph_id": graph_id,
        "created_at": parse_ts(e["created_at"]),
        "updated_at": parse_ts(e["updated_at"]),
    }


def _link_values(graph_id: uuid.UUID, lk: Link) -> dict[str, Any]:
    return {
        **{k: lk[k] for k in LINK_FIELDS},
        "id": uuid.UUID(lk["id"]),
        "source_id": uuid.UUID(lk["source_id"]),
        "target_id": uuid.UUID(lk["target_id"]),
        "graph_id": graph_id,
    }


def reduce_effects(
    effects: Iterable[Effect],
) -> tuple[dict[str, Entity | None], dict[str, Link | None]]:
    """Estado final de cada entidad y enlace tocado (`None`: borrado), en orden."""
    ents: dict[str, Entity | None] = {}
    links: dict[str, Link | None] = {}
    for fx in effects:
        kind = fx["kind"]
        if kind == "entity_upsert":
            ents[fx["entity"]["id"]] = fx["entity"]
        elif kind == "entity_delete":
            ents[fx["id"]] = None
        elif kind == "link_upsert":
            links[fx["link"]["id"]] = fx["link"]
        elif kind == "link_delete":
            links[fx["id"]] = None
    return ents, links


async def _upsert(db: AsyncSession, table: Any, rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    stmt = insert(table)
    cols = {c: stmt.excluded[c] for c in rows[0] if c not in ("id", "graph_id")}
    # La condición impide tocar una fila de otro grafo aunque coincidiera el id.
    stmt = stmt.on_conflict_do_update(
        index_elements=["id"], set_=cols, where=table.c.graph_id == stmt.excluded.graph_id
    )
    await db.execute(stmt, rows)


async def apply_effects(db: AsyncSession, graph_id: uuid.UUID, effects: Iterable[Effect]) -> None:
    """Escribe en `entities` y `links` el resultado de aplicar `effects` en orden."""
    ents, links = reduce_effects(effects)
    dead_links = _uuids(i for i, v in links.items() if v is None)
    dead_ents = _uuids(i for i, v in ents.items() if v is None)
    if dead_links:
        await db.execute(delete(L).where(L.c.graph_id == graph_id, _any(L.c.id, dead_links)))
    if dead_ents:
        await db.execute(delete(E).where(E.c.graph_id == graph_id, _any(E.c.id, dead_ents)))
    await _upsert(db, E, [_entity_values(graph_id, e) for e in ents.values() if e is not None])
    await _upsert(db, L, [_link_values(graph_id, lk) for lk in links.values() if lk is not None])
