"""Grafos de un caso (vacíos en F0)."""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from rastro_api.core.audit.log import record
from rastro_api.core.auth.deps import DB, CurrentUser
from rastro_api.core.cases.access import ensure_can_write, load_case, parse_id
from rastro_api.core.transforms import queue
from rastro_api.core.transforms.runs import queued_job_ids
from rastro_api.db.models import Graph
from rastro_api.schemas import GraphIn, GraphOut

router = APIRouter(tags=["graphs"])
Limit = Annotated[int, Query(ge=1, le=500)]
Offset = Annotated[int, Query(ge=0, le=1_000_000)]
MAX_GRAPHS_PER_CASE = 100


@router.get("/api/cases/{case_id}/graphs", response_model=list[GraphOut])
async def list_graphs(
    case_id: str, user: CurrentUser, db: DB, limit: Limit = 100, offset: Offset = 0
) -> list[Graph]:
    case, _ = await load_case(db, user, case_id)
    stmt = (
        select(Graph)
        .where(Graph.case_id == case.id)
        .order_by(Graph.created_at, Graph.id)
        .limit(limit)
        .offset(offset)
    )
    return list((await db.scalars(stmt)).all())


async def _commit_unique(db: DB) -> None:
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(409, "name_taken") from exc


@router.post("/api/cases/{case_id}/graphs", response_model=GraphOut, status_code=201)
async def create_graph(case_id: str, body: GraphIn, user: CurrentUser, db: DB) -> Graph:
    # El caso queda bloqueado: dos altas simultáneas no pueden pasar ambas de la cuota.
    case, role = await load_case(db, user, case_id, for_update=True)
    ensure_can_write(user, role)
    if case.purged_at is not None:  # F8-03: un caso purgado es de solo lectura
        raise HTTPException(409, "case_purged")
    count = await db.scalar(select(func.count()).select_from(Graph).where(Graph.case_id == case.id))
    if (count or 0) >= MAX_GRAPHS_PER_CASE:
        raise HTTPException(409, "quota_exceeded")
    graph = Graph(case_id=case.id, name=body.name)
    db.add(graph)
    record(db, actor=user.username, action="graph.created", case_id=case.id, target=body.name)
    await _commit_unique(db)
    await db.refresh(graph)
    return graph


async def _load_graph(db: DB, user: CurrentUser, graph_id: str) -> tuple[Graph, str | None]:
    graph = await db.get(Graph, parse_id(graph_id))
    if graph is None:
        raise HTTPException(404, "not_found")
    _, role = await load_case(db, user, str(graph.case_id))
    return graph, role


@router.patch("/api/graphs/{graph_id}", response_model=GraphOut)
async def rename_graph(graph_id: str, body: GraphIn, user: CurrentUser, db: DB) -> Graph:
    graph, role = await _load_graph(db, user, graph_id)
    ensure_can_write(user, role)
    old, graph.name = graph.name, body.name
    record(
        db,
        actor=user.username,
        action="graph.renamed",
        case_id=graph.case_id,
        target=body.name,
        details={"from": old},
    )
    await _commit_unique(db)
    await db.refresh(graph)
    return graph


@router.delete("/api/graphs/{graph_id}", status_code=204)
async def delete_graph(graph_id: str, request: Request, user: CurrentUser, db: DB) -> None:
    graph, role = await _load_graph(db, user, graph_id)
    ensure_can_write(user, role)
    queued = await queued_job_ids(db, graph_id=graph.id)  # F24: salen también de la cola de arq
    record(
        db, actor=user.username, action="graph.deleted", case_id=graph.case_id, target=graph.name
    )
    await db.delete(graph)
    await db.commit()
    await queue.remove(request.app.state.arq, queued)
