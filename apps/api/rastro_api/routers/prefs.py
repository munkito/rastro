"""Preferencias por grafo y usuario (F3b/B2). Lectura del caso basta: no cambian el grafo."""

import json
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert

from rastro_api.core.auth.deps import DB, CurrentUser
from rastro_api.core.cases.access import load_graph
from rastro_api.db.graph_models import GraphPrefs
from rastro_api.schemas import _has_nul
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


def _invalid(loc: list[Any], msg: str, kind: str) -> JSONResponse:
    return JSONResponse({"detail": [{"loc": loc, "msg": msg, "type": kind}]}, status_code=422)


def _parse(raw: bytes) -> PrefsData | JSONResponse:
    """Valida el cuerpo con el acceso ya comprobado (sin acceso, 404 antes que 422, como /ops)."""
    try:
        loose = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        return _invalid(["body"], "JSON no válido", "json_invalid")
    except RecursionError:  # el middleware de profundidad ya lo impide; última red
        return _invalid(["body"], "JSON demasiado anidado", "json_invalid")
    if _has_nul(loose):  # PostgreSQL no admite \x00 en JSONB: 422, no 500
        return _invalid(["body"], "El texto contiene caracteres no válidos", "value_error")
    try:
        return PrefsData.model_validate_json(raw)
    except ValidationError as exc:
        # Sin "input" ni "ctx", y un campo que sobra se señala por su sitio, no por su nombre: nada
        # de lo enviado vuelve en la respuesta.
        errors = [
            {
                "loc": list(e["loc"][:-1] if e["type"] == "extra_forbidden" else e["loc"]),
                "msg": e["msg"],
                "type": e["type"],
            }
            for e in exc.errors()
        ]
        return JSONResponse({"detail": errors}, status_code=422)


@router.put("/api/graphs/{graph_id}/prefs", response_model=PrefsOut)
async def put_prefs(graph_id: str, request: Request, user: CurrentUser, db: DB) -> Any:
    graph, _ = await load_graph(db, user, graph_id)
    parsed = _parse(await request.body())
    if isinstance(parsed, JSONResponse):
        return parsed
    data = parsed.model_dump(mode="json")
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
