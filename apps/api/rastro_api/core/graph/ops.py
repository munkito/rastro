"""Motor de operaciones del grafo (docs/api/F1.md §3).

En una transacción con el grafo bloqueado (`FOR UPDATE`):
1. comprueba la versión (409 con lo pendiente) e idempotencia por `op_id`;
2. carga solo lo que el lote necesita y lo ejecuta en memoria (`runner`), todo o nada (422);
   Un caso purgado por retención no admite operaciones (`CasePurged`, F8-03).
3. comprueba las cuotas, escribe los `effects` en `entities`/`links` y añade las operaciones al
   registro con `seq` consecutivos; `graphs.version` pasa a ser el último `seq`.
"""

import asyncio
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.catalog import generation
from rastro_api.core.graph import oplog, store
from rastro_api.core.graph.model import (
    MAX_ENTITIES_PER_GRAPH,
    MAX_LINKS_PER_GRAPH,
    MAX_OPS_PER_REQUEST,
    Effect,
    parse_ts,
    ts,
)
from rastro_api.core.graph.prefetch import first_need
from rastro_api.core.graph.runner import IndexedOp, run_batch
from rastro_api.core.graph.state import GraphState, NeedMore, Snapshot
from rastro_api.core.graph.typeinfo import CatalogLike
from rastro_api.core.graph.validate import Problem
from rastro_api.db.models import Case, Graph

# Cada `NeedMore` repite el lote entero (auditoría F13): las vueltas se limitan por el trabajo
# total (vueltas por peso del lote), con un mínimo para los lotes grandes y un máximo para los
# pequeños. Pasado el tope, 422 `batch_too_complex` (quien envía puede partir el lote).
MIN_RERUNS = 4
MAX_RERUNS = 50
RERUN_WORK_BUDGET = 250_000


class GraphNotFound(Exception):
    pass


@dataclass
class VersionConflict(Exception):
    version: int
    ops_json: str  # CommittedOp[] desde base_version, ya en JSON
    more: bool


@dataclass
class InvalidOps(Exception):
    errors: list[dict[str, Any]]


class BatchTooComplex(InvalidOps):
    def __init__(self) -> None:
        msg = "El lote necesita demasiadas cargas; envíalo en lotes más pequeños"
        super().__init__([_err(("ops",), msg, "batch_too_complex")])


class QuotaExceeded(Exception):
    pass


class CasePurged(Exception):
    """El caso del grafo se purgó por retención (F8-03): ya no admite operaciones."""


@dataclass
class OpsOutcome:
    version: int
    results: list[dict[str, Any]]
    applied: int
    timing: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class OpIn:
    op_id: uuid.UUID
    type: str
    payload: dict[str, Any]


def batch_weight(ops: list[IndexedOp]) -> int:
    """Trabajo aproximado de una vuelta: una unidad por operación y por elemento de sus listas."""
    weight = 0
    for op in ops:
        weight += 1
        for v in op.payload.values():
            if isinstance(v, list):
                weight += len(v)
    return weight


def max_attempts(ops: list[IndexedOp]) -> int:
    return max(MIN_RERUNS, min(MAX_RERUNS, RERUN_WORK_BUDGET // max(1, batch_weight(ops))))


def _attempt(
    snap: Snapshot,
    fresh: list[IndexedOp],
    catalog: CatalogLike,
    author: str,
    now: str,
    append_only: bool,
) -> tuple[GraphState, list[list[Effect]]]:
    st = GraphState(
        snap, catalog, author=author, now=now, new_id=lambda: str(uuid.uuid4()),
        append_only=append_only,
    )  # fmt: skip
    return st, run_batch(st, fresh)


async def _run(
    db: AsyncSession,
    graph_id: uuid.UUID,
    fresh: list[IndexedOp],
    catalog: CatalogLike,
    author: str,
    now: str,
    append_only: bool = False,
) -> tuple[GraphState, list[list[Effect]]]:
    snap = Snapshot()
    snap.entity_count, snap.link_count = await store.counts(db, graph_id)
    await store.fill(db, graph_id, snap, first_need(fresh, catalog))
    for _ in range(max_attempts(fresh)):
        try:
            # CPU pura: en un hilo, para no parar el bucle de eventos de los demás usuarios
            return await asyncio.to_thread(_attempt, snap, fresh, catalog, author, now, append_only)
        except NeedMore as need:
            await store.fill(db, graph_id, snap, need)
    raise BatchTooComplex


async def submit_ops(
    db: AsyncSession,
    graph_id: uuid.UUID,
    base_version: int,
    ops: list[OpIn],
    *,
    catalog: CatalogLike,
    author: str,
    author_kind: str = "user",
) -> OpsOutcome:
    """Aplica `ops` y deja la sesión lista para `commit` (quien llama confirma o deshace).

    `CatalogChanged` si se instaló o desinstaló un paquete desde que se cargó `catalog`: quien
    llama deshace, recarga el catálogo y reintenta (F6 · E5)."""
    await generation.check(db, catalog)
    lock = select(Graph).where(Graph.id == graph_id).with_for_update()
    graph = await db.scalar(lock.execution_options(populate_existing=True))
    if graph is None:
        raise GraphNotFound
    # bajo el cerrojo del grafo, que la purga toma antes que el del caso: lo que llegue después
    # de purgar (un transform, una importación o una machine que ya corría) no entra
    if await db.scalar(select(Case.purged_at).where(Case.id == graph.case_id)) is not None:
        raise CasePurged
    op_ids = [op.op_id for op in ops]
    if len(set(op_ids)) != len(op_ids):
        dup = next(i for i, o in enumerate(op_ids) if o in op_ids[:i])
        raise InvalidOps([_err(("ops", dup, "op_id"), "op_id repetido", "duplicate_op_id")])
    if base_version != graph.version and (
        base_version > graph.version
        or await oplog.foreign_since(db, graph_id, base_version, op_ids)
    ):
        since = min(base_version, graph.version)
        body, upto, more = await oplog.ops_json(db, graph_id, since, MAX_OPS_PER_REQUEST)
        raise VersionConflict(upto, body, more)
    known = await oplog.known_results(db, graph_id, op_ids)
    fresh = [
        IndexedOp(i, op.type, op.payload) for i, op in enumerate(ops) if str(op.op_id) not in known
    ]
    if not fresh:
        return OpsOutcome(graph.version, [known[str(o)] for o in op_ids], 0)
    now = ts(datetime.now(UTC))
    try:
        # un agente solo añade: sus fusiones no cambian tipos ni valores (F7-mcp §4.9; escaneo
        # CLAUDE-SECURITY-20261222-003033, F9)
        st, effects = await _run(
            db, graph_id, fresh, catalog, author, now, append_only=author_kind == "agent"
        )
    except Problem as exc:
        raise InvalidOps([_err(exc.loc, exc.msg, exc.kind)]) from None
    if (
        st.entity_delta > 0 and st.snap.entity_count + st.entity_delta > MAX_ENTITIES_PER_GRAPH
    ) or (st.link_delta > 0 and st.snap.link_count + st.link_delta > MAX_LINKS_PER_GRAPH):
        raise QuotaExceeded
    seq = graph.version
    rows: list[dict[str, Any]] = []
    new_results: dict[str, dict[str, Any]] = {}
    seq_of: dict[int, uuid.UUID] = {}
    for op, fx in zip(fresh, effects, strict=True):
        seq += 1
        oid = ops[op.index].op_id
        seq_of[op.index] = oid
        new_results[str(oid)] = {"op_id": str(oid), "seq": seq, "effects": fx}
        rows.append(
            {
                "graph_id": graph_id,
                "seq": seq,
                "op_id": oid,
                "type": op.type,
                "payload": op.payload,
                "effects": fx,
                "author": author[:64],
                "author_kind": author_kind,
                "created_at": parse_ts(now),
            }
        )
    await store.apply_effects(db, graph_id, (f for fx in effects for f in fx))
    await oplog.append(db, rows)
    await oplog.append_history(
        db, graph_id, now, [(seq_of[i], eid, prop, old) for i, eid, prop, old in st.history]
    )
    graph.version = seq
    results = [new_results.get(str(o)) or known[str(o)] for o in op_ids]
    return OpsOutcome(seq, results, len(fresh))


def _err(loc: tuple[str | int, ...], msg: str, kind: str) -> dict[str, Any]:
    return {"loc": list(loc), "msg": msg, "type": kind}
