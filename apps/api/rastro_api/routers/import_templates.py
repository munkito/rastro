"""Plantillas de mapeo del asistente de importación, por usuario (F4a-PLAN §1.4)."""

from typing import Annotated, Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert

from rastro_api.core.auth.deps import DB, CurrentUser
from rastro_api.core.cases.access import parse_id
from rastro_api.core.imports.jobs import ImportRejected, check_mapping
from rastro_api.db.import_models import ImportTemplate

router = APIRouter(prefix="/api/import-templates", tags=["imports"])
MAX_TEMPLATES = 50


class TemplateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Annotated[str, Field(min_length=1, max_length=100)]
    columns: Annotated[list[Annotated[str, Field(max_length=200)]], Field(max_length=1000)]
    mapping: dict[str, Any]


def _out(t: ImportTemplate) -> dict[str, Any]:
    return {
        "id": str(t.id),
        "name": t.name,
        "columns": t.columns,
        "mapping": t.mapping,
        "updated_at": t.updated_at.isoformat(),
    }


@router.get("")
async def list_templates(user: CurrentUser, db: DB) -> list[dict[str, Any]]:
    rows = await db.scalars(
        select(ImportTemplate)
        .where(ImportTemplate.user_id == user.id)
        .order_by(ImportTemplate.name)
    )
    return [_out(t) for t in rows]


@router.put("")
async def save_template(body: TemplateIn, user: CurrentUser, db: DB) -> dict[str, Any]:
    """Crea o sustituye la plantilla con ese nombre."""
    try:
        mapping = check_mapping(body.mapping)
    except ImportRejected as exc:
        raise HTTPException(exc.status, exc.code) from None
    name = body.name.strip()
    if not name or "\x00" in name or any("\x00" in c for c in body.columns):
        raise HTTPException(422, "invalid_name")
    exists = await db.scalar(
        select(ImportTemplate.id).where(
            ImportTemplate.user_id == user.id, ImportTemplate.name == name
        )
    )
    count = await db.scalar(
        select(func.count()).select_from(ImportTemplate).where(ImportTemplate.user_id == user.id)
    )
    if exists is None and (count or 0) >= MAX_TEMPLATES:
        raise HTTPException(409, "too_many_templates")
    stmt = (
        insert(ImportTemplate)
        .values(user_id=user.id, name=name, columns=body.columns, mapping=mapping)
        .on_conflict_do_update(
            constraint="uq_import_templates_user_name",
            set_={"columns": body.columns, "mapping": mapping, "updated_at": func.now()},
        )
        .returning(ImportTemplate)
    )
    tpl = (await db.scalars(stmt)).one()
    await db.commit()
    return _out(tpl)


@router.delete("/{template_id}", status_code=204)
async def delete_template(template_id: str, user: CurrentUser, db: DB) -> None:
    tpl = await db.get(ImportTemplate, parse_id(template_id))
    if tpl is None or tpl.user_id != user.id:
        raise HTTPException(404, "not_found")
    await db.delete(tpl)
    await db.commit()
