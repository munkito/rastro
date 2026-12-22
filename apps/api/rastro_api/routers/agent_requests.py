"""Solicitudes del agente que aprueba una persona (F7; docs/api/F7.md §2). Solo cookie de sesión
y CSRF (`/api/*` nunca acepta el token del agente), y solo las del propio usuario: las de otro,
también para un `admin`, dan 404. La lógica está en `core/agents/requests.py`."""

from typing import Annotated, Any

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse

from rastro_api.core.agents import requests, requests_view
from rastro_api.core.agents.requests_run import RequestError, RunDeps, dispatch
from rastro_api.core.auth.deps import DB, CurrentUser, RedisDep
from rastro_api.db.agent_models import REQUEST_STATUSES

router = APIRouter(prefix="/api/agent-requests", tags=["agents"])


def _error(exc: RequestError) -> JSONResponse:
    return JSONResponse({"detail": exc.code, **exc.info}, status_code=exc.status)


@router.get("")
async def list_requests(
    user: CurrentUser,
    db: DB,
    status: Annotated[str | None, Query(max_length=16)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    before: Annotated[str | None, Query(max_length=64)] = None,
) -> Any:
    if status is not None and status not in REQUEST_STATUSES:
        return JSONResponse({"detail": "invalid_status"}, status_code=422)
    try:
        items, pending = await requests.list_for_user(
            db, user.id, status=status, limit=limit, before=before
        )
    except RequestError as exc:
        return _error(exc)
    out = await requests_view.summaries(db, user, items)
    await db.commit()  # la caducidad perezosa escribe
    return {"items": out, "pending": pending}


@router.get("/{request_id}")
async def get_request(request_id: str, user: CurrentUser, db: DB) -> Any:
    try:
        req = await requests.get_for_user(db, user.id, request_id)
    except RequestError as exc:
        return _error(exc)
    out = await requests_view.detail(db, user, req)
    await db.commit()
    return out


@router.post("/{request_id}/approve")
async def approve(
    request_id: str, request: Request, user: CurrentUser, db: DB, redis: RedisDep
) -> Any:
    deps = RunDeps.from_state(request.app.state)
    try:
        outcome = await requests.approve(db, redis, deps, user, request_id)
    except RequestError as exc:
        await db.commit()  # una caducada se queda `expired`
        return _error(exc)
    out = await requests_view.detail(db, user, outcome.request)
    await db.commit()
    await dispatch(request.app.state.arq, outcome)
    return out


@router.post("/{request_id}/reject")
async def reject(request_id: str, user: CurrentUser, db: DB) -> Any:
    try:
        req = await requests.reject(db, user, request_id)
    except RequestError as exc:
        await db.commit()
        return _error(exc)
    out = await requests_view.detail(db, user, req)
    await db.commit()
    return out
