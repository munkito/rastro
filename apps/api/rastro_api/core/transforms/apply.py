"""Aplica la salida de un transform al grafo (ADR 0004, F2-09).

Con el mismo motor de operaciones que la edición manual (fusión incluida), autor
`transform:<id>@<versión>`. Cada entidad y enlace resultante recibe un registro de procedencia,
que va dentro de la operación (`_provenance`, campo que la API no acepta de los clientes) y en la
tabla `provenance`, en la misma transacción. Quien llama confirma la transacción.
"""

import asyncio
import gzip
import math
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.graph.model import MAX_ITEMS_PER_OP, parse_ts, ts
from rastro_api.core.graph.ops import OpIn, OpsOutcome, submit_ops
from rastro_api.core.graph.typeinfo import CatalogLike
from rastro_api.db.graph_models import Entity, Provenance
from rastro_api.db.models import Graph
from rastro_api.db.transform_models import Evidence
from rastro_sdk import OutEntity, TransformSpec

RING = 12  # resultados por anillo alrededor de la entrada
RADIUS = 220.0
RING_STEP = 160.0
MIN_GAP = 110.0  # distancia mínima entre un resultado y cualquier otra entidad
# La etiqueta va a la derecha del icono: dos entidades casi a la misma altura y a menos de un
# ancho de etiqueta se pisan el texto y el lienzo oculta una (F6b-2, captura de sanciones).
LABEL_BAND = 40.0
LABEL_WIDTH = 260.0
# Entidades vecinas que se tienen en cuenta al colocar los resultados (las más cercanas a la
# entrada): un grafo de 100.000 entidades amontonadas no vuelve el cálculo caro (F27).
MAX_NEAR_ENTITIES = 5000
OP_NS = uuid.UUID("5b0c9f1e-6a43-4a57-9d7e-3f1f0e2a7c11")


@dataclass(frozen=True)
class RunInfo:
    run_id: uuid.UUID
    job_id: uuid.UUID
    graph_id: uuid.UUID
    executed_by: str
    parameters: dict[str, Any]  # settings sin secretos
    # F6b-1 D5: atribución de la fuente del transform (`sources[].attribution`)
    attribution: str | None = None


@dataclass(frozen=True)
class RawResponse:
    sha256: str
    url: str
    body: bytes | None  # solo si el caso conserva evidencias


@dataclass
class Applied:
    outcome: OpsOutcome
    committed: list[dict[str, Any]]  # CommittedOp[] para el WebSocket
    entity_ids: list[str]
    # F5: las que creó esta aplicación (`id_map` con `merged: false`), no las fundidas con otras
    created_ids: list[str] = field(default_factory=list)


def fan_positions(
    x: float, y: float, n: int, occupied: Sequence[tuple[float, float]] = ()
) -> list[tuple[float, float]]:
    """Anillos alrededor de la entrada (12 huecos por anillo) que esquivan lo ya ocupado.

    Un hueco a menos de `MIN_GAP` de una entidad existente o de otro resultado se salta, igual que
    uno cuya etiqueta pisaría la de otra (a menos de `LABEL_BAND` de altura y `LABEL_WIDTH` de
    ancho); si el anillo se llena, sigue en el siguiente. Sin nada alrededor, los n primeros
    huecos se reparten por igual en el anillo (como antes).

    Lo ocupado va en una rejilla de celdas de `MIN_GAP`: cada hueco solo mira las 9 celdas de
    alrededor, no todo lo ocupado (antes era cuadrático: auditoría F6, F14 y F27).
    """
    cells: dict[tuple[int, int], list[tuple[float, float]]] = {}
    count_taken = 0

    def cell(p: tuple[float, float]) -> tuple[int, int]:
        return math.floor(p[0] / MIN_GAP), math.floor(p[1] / MIN_GAP)

    def add(p: tuple[float, float]) -> None:
        nonlocal count_taken
        cells.setdefault(cell(p), []).append(p)
        count_taken += 1

    reach = math.ceil(LABEL_WIDTH / MIN_GAP)

    def clear(p: tuple[float, float], t: tuple[float, float]) -> bool:
        if abs(p[1] - t[1]) < LABEL_BAND and abs(p[0] - t[0]) < LABEL_WIDTH:
            return False
        return math.dist(p, t) >= MIN_GAP

    def free(p: tuple[float, float]) -> bool:
        cx, cy = cell(p)
        return all(
            clear(p, t)
            for dx in range(-reach, reach + 1)
            for dy in (-1, 0, 1)
            for t in cells.get((cx + dx, cy + dy), ())
        )

    for p in occupied:
        add(p)
    out: list[tuple[float, float]] = []
    ring = 0
    while len(out) < n:
        left = n - len(out)
        count = RING if count_taken else min(RING, left)
        r = RADIUS + ring * RING_STEP
        for k in range(count):
            if len(out) == n:
                break
            angle = 2 * math.pi * k / count - math.pi / 2
            p = (x + r * math.cos(angle), y + r * math.sin(angle))
            if free(p):
                out.append(p)
                add(p)
        ring += 1
    return out


def _record(
    spec: TransformSpec,
    info: RunInfo,
    input_id: str,
    raw: RawResponse | None,
    now: str,
    evidence_id: uuid.UUID | None,
    extra: str = "",
) -> dict[str, Any]:
    # F6b1-12: la del resultado (p. ej. la licencia de cada registro) va tras la de la fuente
    text = " · ".join(t for t in (info.attribution, extra.strip() if extra else "") if t)
    return {
        "id": str(uuid.uuid4()),
        "transform_id": spec.id,
        "transform_version": spec.version,
        "run_id": str(info.run_id),
        "input_entity_id": input_id,
        "parameters": info.parameters,
        "executed_by": info.executed_by,
        "executed_at": now,
        "source_name": spec.source or spec.id,
        "source_url": raw.url if raw else None,
        "raw_response_sha256": raw.sha256 if raw else None,
        "raw_response_ref": f"evidence:{evidence_id}" if evidence_id else None,
        "attribution": text[:500] or None,
    }


async def apply_results(
    db: AsyncSession,
    *,
    spec: TransformSpec,
    info: RunInfo,
    input_entity: dict[str, Any],
    results: Sequence[OutEntity],
    raws: Sequence[RawResponse],
    catalog: CatalogLike,
) -> Applied | None:
    """None si no hay nada que añadir. Lanza las excepciones de `submit_ops`."""
    if not results:
        return None
    now = ts(datetime.now(UTC))
    last = raws[-1] if raws else None
    evidence_id = None
    for raw in raws:
        if raw.body is not None:
            evidence_id = uuid.uuid4()
            db.add(
                Evidence(
                    id=evidence_id,
                    graph_id=info.graph_id,
                    run_id=info.run_id,
                    sha256=raw.sha256,
                    url=raw.url,
                    body_gz=gzip.compress(raw.body),
                )
            )
    input_id = str(input_entity["id"])
    x0, y0 = float(input_entity["x"]), float(input_entity["y"])
    reach = RADIUS + RING_STEP * (len(results) // RING + 2) + MIN_GAP
    near = (
        await db.execute(
            select(Entity.x, Entity.y)
            .where(
                Entity.graph_id == info.graph_id,
                Entity.x.between(x0 - reach, x0 + reach),
                Entity.y.between(y0 - reach, y0 + reach),
            )
            .order_by(func.power(Entity.x - x0, 2) + func.power(Entity.y - y0, 2))
            .limit(MAX_NEAR_ENTITIES)
        )
    ).all()
    # fuera del bucle de eventos: el worker comparte el bucle con todos los jobs (F14)
    pos = await asyncio.to_thread(
        fan_positions, x0, y0, len(results), [(float(a), float(b)) for a, b in near]
    )
    ents, links, records = [], [], []
    for i, r in enumerate(results):
        er = _record(spec, info, input_id, last, now, evidence_id, r.attribution)
        lr = _record(spec, info, input_id, last, now, evidence_id, r.attribution)
        records.append((f"e{i}", er, f"l{i}", lr))
        ents.append(
            {
                "tmp_id": f"e{i}",
                "type_id": r.type_id,
                "value": r.value,
                "properties": r.properties,
                "x": pos[i][0],
                "y": pos[i][1],
                "note": r.note,
                "weight": r.weight,
                "bookmark": r.bookmark,
                "_provenance": [er],
            }
        )
        link: dict[str, Any] = {
            "tmp_id": f"l{i}",
            "source_id": input_id,
            "target_id": f"e{i}",
            "label": r.link_label,
            "style": r.link_style,
            "thickness": r.link_thickness,
            "properties": r.link_properties,
            "_provenance": [lr],
        }
        if r.link_color:
            link["color"] = r.link_color
        links.append(link)
    author = f"transform:{spec.id}@{spec.version}"

    async def submit(kind: str, items: list[dict[str, Any]]) -> tuple[list[OpIn], OpsOutcome]:
        ops = [
            OpIn(
                uuid.uuid5(OP_NS, f"{info.job_id}:{kind}{n}"),
                f"add_{kind}",
                {kind: items[start : start + MAX_ITEMS_PER_OP]},
            )
            for n, start in enumerate(range(0, len(items), MAX_ITEMS_PER_OP))
        ]
        version = await db.scalar(
            select(Graph.version).where(Graph.id == info.graph_id).with_for_update()
        )
        out = await submit_ops(
            db,
            info.graph_id,
            int(version or 0),
            ops,
            catalog=catalog,
            author=author,
            author_kind="transform",
        )
        return ops, out

    # primero las entidades: un resultado que se funde con la propia entrada no lleva enlace
    ent_ops, outcome = await submit("entities", ents)
    ids: dict[str, str] = {}
    created: dict[str, None] = {}
    for res in outcome.results:
        for fx in res["effects"]:
            if fx["kind"] == "id_map":
                ids[fx["tmp_id"]] = fx["id"]
                if not fx.get("merged"):
                    created[fx["id"]] = None
    links = [lk for lk in links if ids.get(lk["target_id"], input_id) != input_id]
    for lk in links:
        lk["target_id"] = ids[lk["target_id"]]
    pairs = list(zip(ent_ops, outcome.results, strict=True))
    if links:
        link_ops, link_out = await submit("links", links)
        pairs += list(zip(link_ops, link_out.results, strict=True))
        outcome = OpsOutcome(
            link_out.version, outcome.results + link_out.results, outcome.applied + link_out.applied
        )
        for res in link_out.results:
            for fx in res["effects"]:
                if fx["kind"] == "id_map":
                    ids[fx["tmp_id"]] = fx["id"]
    rows = []
    for et, er, lt, lr in records:
        for kind, tmp, rec in (("entity", et, er), ("link", lt, lr)):
            if tmp in ids:
                rows.append(
                    {
                        **_row(rec),
                        "graph_id": info.graph_id,
                        "subject_kind": kind,
                        "subject_id": uuid.UUID(ids[tmp]),
                    }
                )
    if rows:
        await db.execute(insert(Provenance), rows)
    committed = [
        {
            **res,
            "type": op.type,
            "payload": op.payload,
            "author": author,
            "author_kind": "transform",
            "created_at": now,
        }
        for op, res in pairs
    ]
    return Applied(
        outcome,
        committed,
        [ids[f"e{i}"] for i in range(len(results)) if f"e{i}" in ids],
        list(created),
    )


def _row(rec: dict[str, Any]) -> dict[str, Any]:
    out = dict(rec)
    for k in ("id", "run_id", "input_entity_id"):
        out[k] = uuid.UUID(out[k]) if out[k] else None
    out["executed_at"] = parse_ts(out["executed_at"])
    return out
