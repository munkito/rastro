"""Interruptores de automatización del admin (F5-17; docs/api/F5.md §4.1): triggers, tope de
entradas por grafo y hora y programaciones. Las variables de entorno mandan sobre ellos."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from rastro_api.core.audit.log import record
from rastro_api.core.auth.deps import DB, require_roles
from rastro_api.core.machines import scope, trigger_settings
from rastro_api.db.machine_models import MachineSettings
from rastro_api.db.models import User
from rastro_api.settings import get_settings

router = APIRouter(tags=["admin"])
Admin = Annotated[User, Depends(require_roles("admin"))]
FIELDS = ("triggers_enabled", "triggers_per_graph_hour", "schedules_enabled")


class SettingsIn(BaseModel):
    model_config = ConfigDict(
        extra="forbid", strict=True
    )  # "off" o "5" no valen como bool o número
    triggers_enabled: bool = True
    triggers_per_graph_hour: int | None = Field(default=None, ge=1, le=10_000)
    schedules_enabled: bool = True


@router.get("/api/admin/machines/settings")
async def get_machine_settings(_: Admin, db: DB) -> dict[str, Any]:
    return trigger_settings.settings_out(await trigger_settings.load(db), get_settings())


@router.put("/api/admin/machines/settings")
async def put_machine_settings(
    body: SettingsIn, request: Request, user: Admin, db: DB
) -> dict[str, Any]:
    row = await db.get(MachineSettings, trigger_settings.SETTINGS_ID, with_for_update=True)
    if row is None:
        row = MachineSettings(
            id=trigger_settings.SETTINGS_ID, triggers_enabled=True, schedules_enabled=True
        )
        db.add(row)
    changes: dict[str, list[Any]] = {}
    for name in FIELDS:
        if name not in body.model_fields_set:  # lo que no viene no cambia
            continue
        old, new = getattr(row, name), getattr(body, name)
        if old != new:
            changes[name] = [old, new]
            setattr(row, name, new)
    if not changes:  # nada que cambiar: ni autor nuevo ni auditoría
        await db.rollback()
        return trigger_settings.settings_out(await trigger_settings.load(db), get_settings())
    row.updated_by, row.updated_at = user.username, scope.now()
    record(
        db, actor=user.username, action="machine.settings_changed",
        target="machine_settings", details={"changes": changes},
    )  # fmt: skip
    await db.commit()
    if changes.get("triggers_enabled") == [True, False]:
        # al volver a encender, el barrido solo retoma la última hora
        await trigger_settings.mark_off(request.app.state.redis)
    return trigger_settings.settings_out(row, get_settings())
