"""Estado y operaciones del grafo (docs/api/F1.md §2 y §3)."""

import json
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from rastro_api.core.audit.log import record
from rastro_api.core.auth.deps import DB, CurrentUser
from rastro_api.core.cases.access import ensure_can_write, load_graph
from rastro_api.core.catalog import CatalogDep
from rastro_api.core.catalog.generation import CatalogChanged
from rastro_api.core.graph.model import MAX_OPS_PER_REQUEST, OPS_MAX_BODY_BYTES
from rastro_api.core.graph.oplog import ops_json
from rastro_api.core.graph.ops import (
    CasePurged,
    GraphNotFound,
    InvalidOps,
    OpIn,
    QuotaExceeded,
    VersionConflict,
    submit_ops,
)
from rastro_api.core.graph.read import STATE_MAX_BYTES, StateFormat, state_json
from rastro_api.core.graph.schemas import MAX_VERSION, OpsIn
from rastro_api.core.jsonlimits import TOO_DEEP_DETAIL
from rastro_api.core.membudget import POOL
from rastro_api.core.packages.runtime import refresh_state
from rastro_api.core.slots import UserSlots
from rastro_api.schemas import _has_nul

router = APIRouter(tags=["graph"])
JSON = "application/json"
# `/state` guarda hasta STATE_MAX_BYTES (128 MiB) por petición en memoria: dos huecos para todo el
# proceso y uno por usuario, y cada petición reserva sus 128 MiB del presupuesto común de memoria
# (`core/membudget.py`, F12); sin hueco o sin memoria tras STATE_WAIT s, 429 `state_busy` (F35).
# Decidido por Claude; revisable.
STATE_SLOTS = UserSlots(2, 1)
STATE_WAIT = 3.0


@router.get("/api/graphs/{graph_id}/state")
async def get_state(
    graph_id: str,
    user: CurrentUser,
    db: DB,
    format: Annotated[StateFormat, Query()] = "objects",
) -> Response:
    graph, _ = await load_graph(db, user, graph_id)
    slots, pool, uid = STATE_SLOTS, POOL, user.id
    if not await slots.acquire(uid, STATE_WAIT):
        return JSONResponse({"detail": "state_busy"}, status_code=429)
    try:
        if not await pool.reserve(STATE_MAX_BYTES, STATE_WAIT):
            return JSONResponse({"detail": "state_busy"}, status_code=429)
        try:
            body = await state_json(db, graph.id, format)
        finally:
            pool.release(STATE_MAX_BYTES)
    finally:
        slots.release(uid)
    if body is None:
        raise HTTPException(404, "not_found")
    return Response(body, media_type=JSON)


@router.get("/api/graphs/{graph_id}/ops")
async def get_ops(
    graph_id: str,
    user: CurrentUser,
    db: DB,
    since: Annotated[int, Query(ge=0, le=MAX_VERSION)] = 0,
    limit: Annotated[int, Query(ge=1, le=MAX_OPS_PER_REQUEST)] = 1000,
) -> Response:
    graph, _ = await load_graph(db, user, graph_id)
    body, version, more = await ops_json(db, graph.id, since, limit)
    flag = "true" if more else "false"
    return Response(f'{{"version":{version},"ops":{body},"more":{flag}}}', media_type=JSON)


async def _read_body(request: Request) -> bytes:
    """Cuerpo con límite contado al leer: no basta con Content-Length (puede faltar)."""
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > OPS_MAX_BODY_BYTES:
            raise HTTPException(413, "body_too_large")
        chunks.append(chunk)
    return b"".join(chunks)


def _invalid(errors: list[dict[str, Any]]) -> JSONResponse:
    return JSONResponse({"detail": errors}, status_code=422)


def _parse(raw: bytes) -> OpsIn | JSONResponse:
    try:
        data = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        return _invalid([{"loc": ["body"], "msg": "JSON no válido", "type": "json_invalid"}])
    except RecursionError:  # el middleware ya lo impide; esto es la última red
        return _invalid(TOO_DEEP_DETAIL)
    if _has_nul(data):
        return _invalid(
            [
                {
                    "loc": ["body"],
                    "msg": "El texto contiene caracteres no válidos",
                    "type": "value_error",
                }
            ]
        )
    try:
        return OpsIn.model_validate(data)
    except ValidationError as exc:
        # Sin "input" ni "ctx": un 422 nunca devuelve lo enviado.
        return _invalid(
            [{"loc": list(e["loc"]), "msg": e["msg"], "type": e["type"]} for e in exc.errors()]
        )


@router.post("/api/graphs/{graph_id}/ops")
async def post_ops(
    graph_id: str, request: Request, user: CurrentUser, db: DB, catalog: CatalogDep
) -> Response:
    graph, role = await load_graph(db, user, graph_id)
    ensure_can_write(user, role)
    parsed = _parse(await _read_body(request))
    if isinstance(parsed, JSONResponse):
        return parsed
    ops = [OpIn(op.op_id, op.type, parsed.payload_of(i)) for i, op in enumerate(parsed.ops)]
    # tras un rollback, `graph` y `user` caducan: lo que hace falta, antes
    gid, case_id, author = graph.id, graph.case_id, user.username
    try:
        try:
            outcome = await submit_ops(
                db, gid, parsed.base_version, ops, catalog=catalog, author=author
            )
        except CatalogChanged:
            # se instaló o desinstaló un paquete (F6 · E5): una vez más con el catálogo nuevo
            await db.rollback()
            await refresh_state(request.app.state, force=True)
            outcome = await submit_ops(
                db, gid, parsed.base_version, ops, catalog=request.app.state.catalog, author=author
            )
    except CatalogChanged as exc:
        await db.rollback()
        raise HTTPException(409, "catalog_changed") from exc
    except GraphNotFound as exc:
        raise HTTPException(404, "not_found") from exc
    except CasePurged as exc:
        await db.rollback()
        raise HTTPException(409, "case_purged") from exc
    except VersionConflict as conflict:
        await db.rollback()
        more = "true" if conflict.more else "false"
        body = (
            f'{{"detail":"version_conflict","version":{conflict.version},'
            f'"more":{more},"ops":{conflict.ops_json}}}'
        )
        return Response(body, status_code=409, media_type=JSON)
    except InvalidOps as invalid:
        await db.rollback()
        return _invalid(invalid.errors)
    except QuotaExceeded as exc:
        await db.rollback()
        raise HTTPException(409, "quota_exceeded") from exc
    record(
        db,
        actor=author,
        action="graph.ops",
        case_id=case_id,
        target=str(gid),
        details={
            "graph_id": str(gid),
            "count": len(ops),
            "applied": outcome.applied,
            "types": sorted({op.type for op in ops}),
        },
    )
    await db.commit()
    return JSONResponse({"version": outcome.version, "results": outcome.results})
