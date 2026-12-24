"""Purga por retención de un caso (F8 · D1; F8-03).

En una transacción, con los grafos y el caso bloqueados en el mismo orden que el borrado de un
caso y el worker (grafos y después caso) y los grafos releídos con el caso bloqueado (`_lock`):

1. comprueba bajo el bloqueo que sigue vencido (y, en el barrido, pasada la gracia) y sin purgar:
   una prórroga que llegue a la vez gana;
2. borra de cada grafo las entidades cuyo tipo es de categoría `personal` **o no está en el
   catálogo** (un paquete desinstalado: ante la duda, personal) con la operación normal `delete`
   (autor `system:retention`, `author_kind = system`): sus enlaces caen con ellas y los clientes
   conectados lo reciben como cualquier otra operación;
3. tacha sus valores en el registro de operaciones (`purge_redact.py`) y borra su procedencia e
   historia, las evidencias (respuestas en bruto) de los grafos del caso y su caché de transforms;
4. borra las importaciones, los informes y las preferencias de sus grafos y cancela las propuestas
   pendientes del agente (`purge_extra.py`);
5. archiva el caso, pone `purged_at` y audita `case.retention_purged` con recuentos, sin valores.
   Desde ahí el caso es de solo lectura: `submit_ops`, transforms, machines, importaciones y
   propuestas del agente dan 409 `case_purged`.

Quien llama confirma. Si el catálogo cambió (`CatalogChanged`), deshace, recarga y reintenta.
"""

import uuid
from collections.abc import Iterator, Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Any, Protocol

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.audit.log import record
from rastro_api.core.cases.purge_extra import purge_case_extra
from rastro_api.core.cases.purge_redact import redact_graph
from rastro_api.core.cases.retention import SYSTEM_ACTOR, SYSTEM_KIND
from rastro_api.core.graph.model import MAX_DELETE_IDS
from rastro_api.core.graph.ops import OpIn, submit_ops
from rastro_api.db.graph_models import Entity
from rastro_api.db.models import Case, Graph
from rastro_api.db.transform_models import Evidence, TransformCache


class PurgeCatalog(Protocol):
    version: str

    def type_ids(self) -> list[str]: ...

    def get(self, type_id: str) -> dict[str, object] | None: ...

    def is_ancestor(self, ancestor_id: str, type_id: str) -> bool: ...


class PurgeRefused(Exception):
    """`not_found`, `already_purged`, `not_expired` o `not_due` (aún en la gracia)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def personal_types(catalog: PurgeCatalog) -> list[str]:
    return [t for t in catalog.type_ids() if (catalog.get(t) or {}).get("category") == "personal"]


def safe_types(catalog: PurgeCatalog) -> list[str]:
    """Los tipos del catálogo que no son personales: todo lo demás (también un tipo que ya no
    está en el catálogo) se purga."""
    return [t for t in catalog.type_ids() if (catalog.get(t) or {}).get("category") != "personal"]


def _chunks(ids: Sequence[Any], size: int) -> Iterator[Sequence[Any]]:
    for start in range(0, len(ids), size):
        yield ids[start : start + size]


async def _graph_ids(db: AsyncSession, case_id: uuid.UUID) -> list[uuid.UUID]:
    """Los grafos del caso, bloqueados en orden de id."""
    lock = select(Graph.id).where(Graph.case_id == case_id).order_by(Graph.id).with_for_update()
    return list((await db.scalars(lock)).all())


async def _lock(db: AsyncSession, case_id: uuid.UUID) -> tuple[Case | None, list[uuid.UUID]]:
    """Grafos y después caso (el orden del borrado del caso y del worker: al revés se
    interbloquean con un transform en curso) y, **con el caso ya bloqueado**, los grafos otra vez:
    `create_graph` necesita ese bloqueo, así que el conjunto ya no puede crecer, y el que se creó
    mientras se esperaba un grafo ocupado (READ COMMITTED no lo ve en la primera lectura) entra."""
    first = await _graph_ids(db, case_id)
    stmt = select(Case).where(Case.id == case_id).with_for_update()
    case = await db.scalar(stmt.execution_options(populate_existing=True))
    gids = await _graph_ids(db, case_id)
    return case, sorted({*first, *gids})


def _check(case: Case | None, today: date, grace_days: int | None) -> Case:
    if case is None:
        raise PurgeRefused("not_found")
    if case.purged_at is not None:
        raise PurgeRefused("already_purged")
    if case.retention_until > today:
        raise PurgeRefused("not_expired")
    if grace_days is not None and case.retention_until + timedelta(days=grace_days) > today:
        raise PurgeRefused("not_due")
    return case


async def _purge_graph(
    db: AsyncSession, gid: uuid.UUID, safe: list[str], catalog: PurgeCatalog
) -> tuple[list[str], list[str]]:
    """Borra las entidades personales (o de tipo desconocido) del grafo; devuelve los ids de
    entidades y enlaces."""
    victims = [
        str(e)
        for e in (
            await db.scalars(
                select(Entity.id)
                .where(Entity.graph_id == gid, Entity.type_id.not_in(safe))
                .order_by(Entity.id)
            )
        ).all()
    ]
    if not victims:
        return [], []
    version = int(await db.scalar(select(Graph.version).where(Graph.id == gid)) or 0)
    ops = [
        OpIn(uuid.uuid4(), "delete", {"entity_ids": list(part)})
        for part in _chunks(victims, MAX_DELETE_IDS)
    ]
    out = await submit_ops(
        db, gid, version, ops, catalog=catalog, author=SYSTEM_ACTOR, author_kind=SYSTEM_KIND
    )
    entities: list[str] = []
    links: list[str] = []
    for res in out.results:
        for fx in res["effects"]:
            if fx["kind"] == "entity_delete":
                entities.append(fx["id"])
            elif fx["kind"] == "link_delete":
                links.append(fx["id"])
    return entities, links


async def purge_case(
    db: AsyncSession,
    case_id: uuid.UUID,
    *,
    catalog: PurgeCatalog,
    today: date,
    actor: str = SYSTEM_ACTOR,
    actor_kind: str = SYSTEM_KIND,
    grace_days: int | None = None,
    trigger: str = "auto",
) -> dict[str, Any]:
    """Purga el caso y devuelve los recuentos. `grace_days` (barrido): exige haber pasado la
    gracia; sin él (a mano), basta con que haya vencido."""
    case, gids = await _lock(db, case_id)
    case = _check(case, today, grace_days)
    safe = safe_types(catalog)
    counts: dict[str, int] = {"graphs": len(gids), "entities": 0, "links": 0, "evidence": 0,
                              "cache": 0, "provenance": 0, "history": 0,
                              "ops_redacted": 0}  # fmt: skip
    for gid in gids:
        entities, links = await _purge_graph(db, gid, safe, catalog)
        counts["entities"] += len(entities)
        counts["links"] += len(links)
        red = await redact_graph(db, gid, safe_types=safe, entities=entities, links=links)
        for key, n in red.items():
            counts[key] += n
        res = await db.execute(delete(Evidence).where(Evidence.graph_id == gid))
        counts["evidence"] += int(getattr(res, "rowcount", 0) or 0)
    res = await db.execute(delete(TransformCache).where(TransformCache.case_id == case.id))
    counts["cache"] = int(getattr(res, "rowcount", 0) or 0)
    counts.update(await purge_case_extra(db, case.id, gids))
    case.status = "archived"
    case.purged_at = datetime.now(UTC)
    record(
        db, actor=actor, actor_kind=actor_kind, action="case.retention_purged",
        case_id=case.id, details={"trigger": trigger, **counts},
    )  # fmt: skip
    return {"trigger": trigger, **counts}
