"""Alcance S, creadas C y conjunto de trabajo W de una ejecución (F5-PLAN §1.4) en
`machine_run_entities`, y las filas de sus pasos en `machine_run_steps`.

- S: todas las filas de la ejecución; C: las de `created`; W: las de `ws_gen` igual al de la
  ejecución. Cambiar W es subir `ws_gen` y marcar las nuevas, sin borrar nada.
- Una fila recién apuntada por un job lleva `ws_gen = -1`: no entra en W hasta que su paso
  cierra. `step_seq` es el último paso que la devolvió (o la entrada, 0).
- `created` solo pasa a verdadero si el efecto `id_map` de su propia ejecución tenía
  `merged: false`; nunca se vuelve falso (una ejecución ajena que funde con ella no la cambia).
"""

import uuid
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.machines import view_batches
from rastro_api.core.machines.events import MAX_PRODUCED
from rastro_api.db.graph_models import Entity
from rastro_api.db.machine_models import MachineRun, MachineRunEntity, MachineRunStep
from rastro_sdk.machines import EntityView

CHUNK = 5000  # ids por sentencia (asyncpg admite 32.767 parámetros)
PENDING_GEN = -1


def _chunks(ids: Sequence[Any]) -> Iterable[Sequence[Any]]:
    for start in range(0, len(ids), CHUNK):
        yield ids[start : start + CHUNK]


async def record(
    db: AsyncSession,
    run_id: uuid.UUID,
    step_seq: int,
    ids: Iterable[str | uuid.UUID],
    created: Iterable[str | uuid.UUID] = (),
    *,
    ws_gen: int = PENDING_GEN,
) -> None:
    """Apunta entidades tocadas por la ejecución (en la transacción de quien llama)."""
    made = {uuid.UUID(str(i)) for i in created}
    rows = [
        {"run_id": run_id, "entity_id": e, "step_seq": step_seq, "created": e in made,
         "ws_gen": ws_gen}
        for e in dict.fromkeys(uuid.UUID(str(i)) for i in ids)
    ]  # fmt: skip
    for chunk in _chunks(rows):
        stmt = insert(MachineRunEntity).values(list(chunk))
        await db.execute(
            stmt.on_conflict_do_update(
                index_elements=["run_id", "entity_id"],
                set_={
                    "step_seq": stmt.excluded.step_seq,
                    "created": MachineRunEntity.created | stmt.excluded.created,
                },
            )
        )


async def count(db: AsyncSession, run_id: uuid.UUID) -> int:
    n = await db.scalar(
        select(func.count()).select_from(MachineRunEntity).where(MachineRunEntity.run_id == run_id)
    )
    return int(n or 0)


def _members(run: MachineRun, working: bool, *cols: Any) -> Any:
    stmt = (
        select(*cols)
        .join(MachineRunEntity, MachineRunEntity.entity_id == Entity.id)
        .where(MachineRunEntity.run_id == run.id, Entity.graph_id == run.graph_id)
        .order_by(MachineRunEntity.step_seq, Entity.id)
    )
    return stmt.where(MachineRunEntity.ws_gen == run.ws_gen) if working else stmt


async def views(
    db: AsyncSession, run: MachineRun, *, working: bool = True
) -> list[tuple[uuid.UUID, EntityView]]:
    """Las entidades de W (o de S) que siguen en el grafo, **sin** `properties` (auditoría 21/12,
    F2: `run`, `parallel` y `bookmark` no las miran; las expresiones las leen por tandas)."""
    cols = (Entity.id, Entity.type_id, Entity.value, Entity.bookmark)
    rows = (await db.execute(_members(run, working, *cols))).all()
    return [(i, EntityView(t, v, {}, b)) for i, t, v, b in rows]


async def heads(
    db: AsyncSession, run: MachineRun, *, working: bool = True
) -> list[tuple[uuid.UUID, EntityView, int]]:
    """Como `views`, con los bytes de las propiedades de cada una (medidos en la BD)."""
    cols = (Entity.id, Entity.type_id, Entity.value, Entity.bookmark, view_batches.size_column())
    rows = (await db.execute(_members(run, working, *cols))).all()
    return [(i, EntityView(t, v, {}, b), int(n)) for i, t, v, b, n in rows]


async def set_working(db: AsyncSession, run: MachineRun, ids: Iterable[uuid.UUID]) -> None:
    """W pasa a ser exactamente `ids` (que ya están en S)."""
    run.ws_gen += 1
    for chunk in _chunks(list(dict.fromkeys(ids))):
        await db.execute(
            update(MachineRunEntity)
            .where(MachineRunEntity.run_id == run.id, MachineRunEntity.entity_id.in_(chunk))
            .values(ws_gen=run.ws_gen)
        )


async def produced(db: AsyncSession, run: MachineRun, seq: int) -> list[uuid.UUID]:
    """Lo que devolvieron las ejecuciones hijas del paso `seq` (y sigue en el grafo)."""
    rows = await db.scalars(
        select(MachineRunEntity.entity_id)
        .join(Entity, Entity.id == MachineRunEntity.entity_id)
        .where(MachineRunEntity.run_id == run.id, MachineRunEntity.step_seq == seq)
        .order_by(MachineRunEntity.entity_id)
    )
    return list(rows.all())


async def created_outside(db: AsyncSession, run: MachineRun) -> list[uuid.UUID]:
    """C \\ W: lo que creó esta ejecución, fuera del conjunto de trabajo y aún en el grafo."""
    rows = await db.scalars(
        select(MachineRunEntity.entity_id)
        .join(Entity, Entity.id == MachineRunEntity.entity_id)
        .where(
            MachineRunEntity.run_id == run.id,
            MachineRunEntity.created.is_(True),
            MachineRunEntity.ws_gen != run.ws_gen,
            Entity.graph_id == run.graph_id,
        )
        .order_by(MachineRunEntity.entity_id)
    )
    return list(rows.all())


def now() -> datetime:
    return datetime.now(UTC)


def add_step(
    db: AsyncSession,
    run: MachineRun,
    *,
    seq: int,
    index: int,
    kind: str,
    path: str | None = None,
    status: str = "running",
    **values: Any,
) -> MachineRunStep:
    row = MachineRunStep(
        run_id=run.id,
        seq=seq,
        path=path if path is not None else str(index),
        index=index,
        kind=kind,
        status=status,
        transform_run_ids=values.pop("transform_run_ids", []),
        inputs=values.pop("inputs", 0),
        outputs=values.pop("outputs", 0),
        started_at=now(),
        **values,
    )
    if status != "running":
        row.finished_at = row.started_at
    db.add(row)
    return row


async def step_rows(db: AsyncSession, run_id: uuid.UUID, seq: int) -> list[MachineRunStep]:
    rows = await db.scalars(
        select(MachineRunStep)
        .where(MachineRunStep.run_id == run_id, MachineRunStep.seq == seq)
        .order_by(MachineRunStep.path)
    )
    return list(rows.all())


def step_event(kind: str, row: MachineRunStep, **extra: Any) -> dict[str, Any]:
    return {
        "type": kind,
        "seq": row.seq,
        "path": row.path,
        "index": row.index,
        "kind": row.kind,
        **extra,
    }


def finished_event(
    row: MachineRunStep, ids: Sequence[uuid.UUID], *, cached: int = 0, failed: int = 0
) -> dict[str, Any]:
    """`op_seq_from`/`op_seq_to` (deshacer un `delete_unselected`) y, en `run`/`parallel`,
    cuántos jobs salieron de la caché o fallaron."""
    return step_event(
        "step_finished",
        row,
        status=row.status,
        outputs=row.outputs,
        produced=[str(i) for i in ids[:MAX_PRODUCED]],
        note=row.note,
        op_seq_from=row.op_seq_from,
        op_seq_to=row.op_seq_to,
        cached=cached,
        failed=failed,
    )
