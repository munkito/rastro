"""Aplica una importación ya analizada al grafo (F4a-PLAN §1.2, ADR 0011).

Todo en una transacción con el grafo bloqueado, como el resultado de un transform (ADR 0004):
primero las entidades (la fusión del servidor une las repetidas), luego los enlaces con los ids
reales, después la procedencia y las evidencias. Quien llama confirma o deshace.
"""

import asyncio
import gzip
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import func, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.graph.model import MAX_ITEMS_PER_OP
from rastro_api.core.graph.ops import OpIn, submit_ops
from rastro_api.core.graph.typeinfo import CatalogLike
from rastro_api.core.imports.build import Built
from rastro_api.core.transforms.apply import _row
from rastro_api.db.graph_models import Entity, Provenance
from rastro_api.db.models import Graph
from rastro_api.db.transform_models import Evidence

# Ya no se usa para los op_ids (ver `submit`): se conserva para reconocer las antiguas.
OP_NS = uuid.UUID("0f6b1c2e-5a7d-4e8b-9c3f-1d2e3f4a5b6c")
Progress = Callable[[int], Awaitable[None]]


@dataclass
class Outcome:
    seq_from: int | None = None
    seq_to: int | None = None
    entities_created: int = 0
    entities_merged: int = 0
    links_created: int = 0
    links_merged: int = 0
    evidences_kept: int = 0
    evidences_dropped: int = 0
    warnings: list[str] = field(default_factory=list)


async def free_space(db: AsyncSession, graph_id: uuid.UUID) -> tuple[float, float]:
    """Dónde colocar lo que no trae posición: a la derecha de lo que hay."""
    row = (
        await db.execute(
            select(func.max(Entity.x), func.min(Entity.y)).where(Entity.graph_id == graph_id)
        )
    ).one()
    return (float(row[0]) + 300.0 if row[0] is not None else 0.0, float(row[1] or 0.0))


def _relink_evidence(built: Built, kept: dict[str, uuid.UUID]) -> None:
    """La procedencia apunta a la evidencia nueva por su hash; si no se guarda, a ninguna."""
    for item in (*built.entities, *built.links):
        for rec in item["_provenance"]:
            sha = rec.get("raw_response_sha256")
            rec["raw_response_ref"] = f"evidence:{kept[sha]}" if sha in kept else None


async def compress_evidences(evidences: dict[str, bytes]) -> dict[str, bytes]:
    """Comprime las evidencias en un hilo: un `.rastro` puede traer hasta 200 MiB y gzip bloquearía
    el bucle de eventos del worker, que comparten todos los jobs (pista del escaneo F6)."""
    return await asyncio.to_thread(
        lambda: {sha: gzip.compress(b, 6) for sha, b in evidences.items()}
    )


async def apply_import(
    db: AsyncSession,
    *,
    job_id: uuid.UUID,
    graph_id: uuid.UUID,
    built: Built,
    evidences: dict[str, bytes],
    keep_evidence: bool,
    filename: str,
    catalog: CatalogLike,
    author: str,
    progress: Progress,
) -> Outcome:
    out = Outcome()
    kept: dict[str, uuid.UUID] = {}
    if evidences and keep_evidence:
        for sha, body_gz in (await compress_evidences(evidences)).items():
            kept[sha] = eid = uuid.uuid4()
            db.add(
                Evidence(
                    id=eid,
                    graph_id=graph_id,
                    run_id=job_id,
                    sha256=sha,
                    url=f"import:{filename}"[:2000],
                    body_gz=body_gz,
                )
            )
        out.evidences_kept = len(kept)
    elif evidences:
        out.evidences_dropped = len(evidences)
        out.warnings.append(
            f"{len(evidences)} evidencias no se guardan: el caso no conserva evidencias"
        )
    _relink_evidence(built, kept)
    chunks = [
        ("entities", built.entities[i : i + MAX_ITEMS_PER_OP])
        for i in range(0, len(built.entities), MAX_ITEMS_PER_OP)
    ]
    ids: dict[str, str] = {}
    total = max(1, len(built.entities) + len(built.links))
    done = 0

    async def submit(kind: str, items: list[dict[str, Any]]) -> None:
        nonlocal done
        version = await db.scalar(
            select(Graph.version).where(Graph.id == graph_id).with_for_update()
        )
        # op_id al azar: uno derivado del id de la importación lo podía plantar antes otro
        # editor del caso y `submit_ops` adoptaría su op (escaneo de F8, F22). La importación
        # va en una sola transacción: si falla no queda nada y al repetirla no hay que adivinar
        op = OpIn(uuid.uuid4(), f"add_{kind}", {kind: items})
        res = await submit_ops(
            db,
            graph_id,
            int(version or 0),
            [op],
            catalog=catalog,
            author=author,
            author_kind="import",
        )
        for r in res.results:
            out.seq_from = r["seq"] if out.seq_from is None else out.seq_from
            out.seq_to = r["seq"]
            for fx in r["effects"]:
                if fx["kind"] != "id_map":
                    continue
                ids[fx["tmp_id"]] = fx["id"]
                if kind == "entities":
                    out.entities_merged += fx["merged"]
                    out.entities_created += not fx["merged"]
                else:
                    out.links_merged += fx["merged"]
                    out.links_created += not fx["merged"]
        done += len(items)
        await progress(min(99, done * 100 // total))

    for kind, items in chunks:
        await submit(kind, items)
    for lk in built.links:
        lk["source_id"], lk["target_id"] = ids[lk["source_id"]], ids[lk["target_id"]]
    for start in range(0, len(built.links), MAX_ITEMS_PER_OP):
        await submit("links", built.links[start : start + MAX_ITEMS_PER_OP])
    rows = [
        {
            **_row(rec),
            "graph_id": graph_id,
            "subject_kind": kind,
            "subject_id": uuid.UUID(ids[item["tmp_id"]]),
        }
        for kind, items in (("entity", built.entities), ("link", built.links))
        for item in items
        if item["tmp_id"] in ids
        for rec in item["_provenance"]
    ]
    for start in range(0, len(rows), 5_000):
        await db.execute(insert(Provenance), rows[start : start + 5_000])
    return out
