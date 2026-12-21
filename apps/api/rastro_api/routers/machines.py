"""Definiciones de machines: listar, ver, crear, editar, borrar, duplicar y validar
(F5-05, F5-06; docs/api/F5.md §1). La lógica está en `core/machines`."""

import asyncio
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.auth.deps import DB, CurrentUser
from rastro_api.core.machines import definitions as defs
from rastro_api.core.machines import fingerprint, notify, schedule_fire, scope
from rastro_api.core.machines.check_cache import cached_check, transforms_key
from rastro_api.core.machines.registry import MachineEntry, MachineRegistry, custom_entry
from rastro_api.core.machines.validation import (
    Check,
    check,
    confirm_steps,
    current_transforms,
    disclaimers,
    key_sources,
    optional_sources,
    run_steps,
)
from rastro_api.core.transforms.runs import accepted_disclaimers
from rastro_api.db.machine_models import Machine
from rastro_api.db.models import User
from rastro_sdk.machines.load import CUSTOM_SOURCE, load_machine
from rastro_sdk.machines.model import MachineDef, MachineError, ParallelStep

router = APIRouter(tags=["machines"])
MAX_REF = 100


class YamlIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    yaml: str  # el tope de 64 KiB lo da load_machine (problema `too_large`)


class UpdateIn(YamlIn):
    version: Annotated[int, Field(ge=1)]


def registry(request: Request) -> MachineRegistry:
    reg: MachineRegistry = request.app.state.machines
    return reg


async def context(request: Request, db: AsyncSession) -> defs.Context:
    transforms = await current_transforms(db, request.app.state.transforms)
    return defs.Context(request.app.state.catalog, transforms)


def rejected(exc: defs.MachineRejected) -> JSONResponse:
    return JSONResponse(exc.body(), status_code=exc.status)


def entry_check(entry: MachineEntry, ctx: defs.Context, tkey: str | None = None) -> Check:
    """Validación con caché por huella de definición, catálogo y transforms (F11, 21/12/2026)."""
    return cached_check(entry, ctx.catalog, ctx.transforms, tkey)


def _count_steps(defn: MachineDef | None) -> int:
    if defn is None:
        return 0
    return sum(len(s.branches) if isinstance(s, ParallelStep) else 1 for s in defn.steps)


def _transforms_of(defn: MachineDef | None) -> list[str]:
    if defn is None:
        return []
    ids = [step.transform for _, step in run_steps(defn)] + [t.run for t in defn.triggers]
    return list(dict.fromkeys(ids))


def _iso(value: Any) -> str | None:
    return value.isoformat() if value is not None else None


async def _authors(db: AsyncSession, entries: list[MachineEntry]) -> dict[uuid.UUID, str]:
    ids = {e.row.created_by for e in entries if e.row is not None}
    if not ids:
        return {}
    rows = await db.execute(select(User.id, User.username).where(User.id.in_(ids)))
    return {i: n for i, n in rows.all()}


def summary(
    entry: MachineEntry, chk: Check, user: User, authors: dict[uuid.UUID, str]
) -> dict[str, Any]:
    d, row = entry.defn, entry.row
    editable = (
        row is not None
        and user.role in defs.WRITE_ROLES
        and (row.created_by == user.id or user.role == "admin")
    )
    return {
        "ref": entry.ref,
        "source": "custom" if entry.custom else "package",
        "package": entry.package,
        "display_name": entry.display_name,
        "display_name_en": d.display_name_en if d else None,
        "description": d.description if d else "",
        "inputs": list(d.inputs) if d else [],
        "steps": _count_steps(d),
        # transforms que usa (pasos y triggers), para la web (E7)
        "transforms": _transforms_of(d),
        "triggers": len(d.triggers) if d else 0,
        "schedule": d.schedule if d else None,
        "available": chk.available,
        "unavailable": chk.unavailable(d),
        "editable": editable,
        "version": row.version if row else None,
        "created_by": (
            {"id": str(row.created_by), "username": authors.get(row.created_by)} if row else None
        ),
        "created_at": _iso(row.created_at) if row else None,
        "updated_at": _iso(row.updated_at) if row else None,
    }


async def _extras(
    db: AsyncSession, user: User, defn: MachineDef | None, ctx: defs.Context
) -> dict[str, Any]:
    if defn is None:
        return {"confirm_steps": [], "disclaimers": []}
    with_key = await key_sources(db, user.id, optional_sources(defn, ctx.transforms))
    accepted = await accepted_disclaimers(db, user)
    return {
        "confirm_steps": confirm_steps(defn, ctx.transforms, with_key),
        "disclaimers": disclaimers(defn, ctx.transforms, accepted),
    }


async def detail(
    db: AsyncSession, entry: MachineEntry, user: User, ctx: defs.Context
) -> dict[str, Any]:
    chk = entry_check(entry, ctx)
    out = summary(entry, chk, user, await _authors(db, [entry]))
    out["yaml"] = entry.yaml
    out["definition"] = dict(entry.defn.raw) if entry.defn is not None else None
    out["problems"] = [p.to_dict() for p in chk.problems]
    out["definition_sha256"] = fingerprint.of(entry)
    out.update(await _extras(db, user, entry.defn, ctx))
    return out


async def _row_detail(db: AsyncSession, row: Machine, user: User, ctx: defs.Context) -> Any:
    return await detail(db, await asyncio.to_thread(custom_entry, row), user, ctx)


@router.get("/api/machines")
async def list_machines(
    request: Request,
    user: CurrentUser,
    db: DB,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
) -> list[dict[str, Any]]:
    entries = await registry(request).page(db, limit=limit, offset=offset)
    ctx = await context(request, db)
    authors = await _authors(db, entries)

    def build() -> list[dict[str, Any]]:
        tkey = transforms_key(ctx.transforms)
        return [summary(e, entry_check(e, ctx, tkey), user, authors) for e in entries]

    return await asyncio.to_thread(build)


@router.post("/api/machines/validate")
async def validate(body: YamlIn, request: Request, user: CurrentUser, db: DB) -> dict[str, Any]:
    """Valida un YAML como machine propia, sin guardar nada (F5-06)."""
    ctx = await context(request, db)
    defn: MachineDef | None = None
    try:
        defn = await asyncio.to_thread(load_machine, body.yaml, source=CUSTOM_SOURCE)
    except MachineError as exc:
        chk = Check(exc.problems)
    else:
        chk = await asyncio.to_thread(check, defn, ctx.catalog, ctx.transforms)
    return {
        "valid": chk.valid,
        "available": chk.available,
        "problems": [p.to_dict() for p in chk.problems],
        **await _extras(db, user, defn, ctx),
    }


@router.get("/api/machines/{ref}")
async def get_machine(ref: str, request: Request, user: CurrentUser, db: DB) -> dict[str, Any]:
    entry = await registry(request).get(db, ref) if len(ref) <= MAX_REF else None
    if entry is None:
        raise HTTPException(404, "not_found")
    return await detail(db, entry, user, await context(request, db))


@router.post("/api/machines", status_code=201)
async def create_machine(body: YamlIn, request: Request, user: CurrentUser, db: DB) -> Any:
    try:
        defs.ensure_writer(user)
        ctx = await context(request, db)
        row = await defs.create(db, ctx, user, body.yaml)
    except defs.MachineRejected as exc:
        return rejected(exc)
    await db.commit()
    return await _row_detail(db, row, user, ctx)


@router.put("/api/machines/{ref}")
async def update_machine(
    ref: str, body: UpdateIn, request: Request, user: CurrentUser, db: DB
) -> Any:
    try:
        ctx = await context(request, db)
        row = await defs.update(db, registry(request), ctx, user, ref, body.yaml, body.version)
    except defs.MachineRejected as exc:
        return rejected(exc)
    await db.commit()
    return await _row_detail(db, row, user, ctx)


@router.delete("/api/machines/{ref}", status_code=204)
async def delete_machine(ref: str, request: Request, user: CurrentUser, db: DB) -> Response:
    try:
        await defs.remove(db, registry(request), user, ref)
    except defs.MachineRejected as exc:
        return rejected(exc)
    deliveries = await schedule_fire.stop_for_machine(db, ref, user=user, now=scope.now())
    await db.commit()
    await notify.enqueue(request.app.state.arq, deliveries)
    return Response(status_code=204)


@router.post("/api/machines/{ref}/duplicate", status_code=201)
async def duplicate_machine(ref: str, request: Request, user: CurrentUser, db: DB) -> Any:
    try:
        defs.ensure_writer(user)
        ctx = await context(request, db)
        row = await defs.duplicate(db, registry(request), ctx, user, ref)
    except defs.MachineRejected as exc:
        return rejected(exc)
    await db.commit()
    return await _row_detail(db, row, user, ctx)
