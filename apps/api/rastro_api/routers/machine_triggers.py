"""Activación de los triggers de una machine en un grafo (F5-16; docs/api/F5.md §4). La lógica
está en `core/machines/triggers.py`; el barrido, en `core/machines/trigger_fire.py`."""

from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from rastro_api.core.auth.deps import DB, CurrentUser
from rastro_api.core.cases.access import ensure_can_write, load_case, load_graph
from rastro_api.core.machines import trigger_settings, triggers, views
from rastro_api.core.machines.launch import LaunchRejected
from rastro_api.core.machines.registry import MachineRegistry
from rastro_api.settings import get_settings

router = APIRouter(tags=["machines"])


class TriggerIn(BaseModel):
    model_config = ConfigDict(
        extra="forbid", strict=True
    )  # "off" o "5" no valen como bool o número
    enabled: bool
    confirm: bool = False
    disclaimers_accepted: bool = False
    definition_sha256: str | None = Field(default=None, max_length=64)


async def _globally_on(db: DB) -> bool:
    row = await trigger_settings.load(db)
    return trigger_settings.effective(row, get_settings()).triggers


@router.get("/api/graphs/{graph_id}/triggers")
async def list_triggers(
    graph_id: str, request: Request, user: CurrentUser, db: DB
) -> list[dict[str, Any]]:
    graph, _ = await load_graph(db, user, graph_id)
    machines: MachineRegistry = request.app.state.machines
    rows = await triggers.list_rows(db, graph.id)
    names = await views.usernames(db, {r.enabled_by for r in rows if r.enabled_by})
    on = await _globally_on(db)
    out = []
    for row in rows:
        entry = await machines.get(db, row.machine_ref)
        name = names.get(row.enabled_by) if row.enabled_by else None
        out.append(triggers.row_out(row, entry, name, globally_on=on))
    return out


@router.put("/api/graphs/{graph_id}/triggers/{machine_ref}")
async def put_trigger(
    graph_id: str,
    machine_ref: str,
    body: TriggerIn,
    request: Request,
    user: CurrentUser,
    db: DB,
) -> Any:
    graph, role = await load_graph(db, user, graph_id)
    ensure_can_write(user, role)
    case, _ = await load_case(db, user, str(graph.case_id))
    try:
        row, entry = await triggers.set_trigger(
            db,
            machines=request.app.state.machines,
            transforms=request.app.state.transforms,
            catalog=request.app.state.catalog,
            user=user,
            graph=graph,
            case=case,
            machine_ref=machine_ref,
            enabled=body.enabled,
            confirm=body.confirm,
            disclaimers_accepted=body.disclaimers_accepted,
            definition_sha256=body.definition_sha256,
        )
    except LaunchRejected as exc:
        await db.rollback()
        return JSONResponse(exc.body(), status_code=exc.status)
    await db.commit()
    names = await views.usernames(db, {row.enabled_by} if row.enabled_by else set())
    name = names.get(row.enabled_by) if row.enabled_by else None
    return triggers.row_out(row, entry, name, globally_on=await _globally_on(db))
