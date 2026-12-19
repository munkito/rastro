"""Preferencias por grafo y usuario (F3b/B2). Lectura del caso basta: no cambian el grafo."""

import json

from fastapi import APIRouter, HTTPException
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert

from rastro_api.core.auth.deps import DB, CurrentUser
from rastro_api.core.cases.access import load_graph
from rastro_api.db.graph_models import GraphPrefs
from rastro_api.schemas_prefs import PREFS_MAX_BYTES, PrefsData, PrefsOut

router = APIRouter(tags=["prefs"])


@router.get("/api/graphs/{graph_id}/prefs", response_model=PrefsOut)
async def get_prefs(graph_id: str, user: CurrentUser, db: DB) -> PrefsOut:
    graph, _ = await load_graph(db, user, graph_id)
    row = await db.scalar(
        select(GraphPrefs).where(GraphPrefs.graph_id == graph.id, GraphPrefs.user_id == user.id)
    )
    if row is None:
        return PrefsOut(data={}, updated_at=None)
    return PrefsOut(data=row.data, updated_at=row.updated_at)


@router.put("/api/graphs/{graph_id}/prefs", response_model=PrefsOut)
async def put_prefs(graph_id: str, body: PrefsData, user: CurrentUser, db: DB) -> PrefsOut:
    graph, _ = await load_graph(db, user, graph_id)
    data = body.model_dump(mode="json")
    if len(json.dumps(data, ensure_ascii=False).encode()) > PREFS_MAX_BYTES:
        raise HTTPException(413, "body_too_large")
    ins = insert(GraphPrefs).values(graph_id=graph.id, user_id=user.id, data=data)
    stmt = ins.on_conflict_do_update(
        index_elements=[GraphPrefs.graph_id, GraphPrefs.user_id],
        set_={"data": ins.excluded.data, "updated_at": func.now()},
    ).returning(GraphPrefs.data, GraphPrefs.updated_at)
    # El último en escribir gana: el upsert es atómico y no compara versiones.
    saved = (await db.execute(stmt)).one()
    await db.commit()
    return PrefsOut(data=saved.data, updated_at=saved.updated_at)
