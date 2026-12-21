"""Machines propias: crear, editar, borrar y duplicar (F5-05, docs/api/F5.md §1).

Reglas (en este orden): `viewer` y `auditor` no escriben (403); una machine de paquete es de
solo lectura (409 `machine_readonly`); una propia solo la editan su autor y un `admin` (403); la
`version` enviada debe ser la guardada (409 `version_conflict`); el YAML debe cargar y validar
sin problemas bloqueantes (422 `machine_invalid`). Como mucho 200 propias por usuario.

El `id` del YAML de una propia es opcional y se ignora: su ref es siempre `custom.<uuid>`.
Cada función deja la transacción lista para `commit` (con su auditoría).
"""

import asyncio
import hashlib
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import yaml
from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.audit.log import record
from rastro_api.core.catalog.service import CatalogService
from rastro_api.core.machines.registry import (
    MachineEntry,
    MachineRegistry,
    custom_ref,
    parse_custom_ref,
)
from rastro_api.core.machines.validation import Transforms, check
from rastro_api.db.machine_models import CONTRACT_VERSION, GraphTrigger, Machine, MachineSchedule
from rastro_api.db.models import User
from rastro_sdk.machines.load import CUSTOM_SOURCE, load_machine
from rastro_sdk.machines.model import MachineDef, MachineError, Problem, blocking

MAX_CUSTOM_PER_USER = 200
WRITE_ROLES = frozenset({"admin", "analyst"})
_ID_LINE = re.compile(r"^id[ \t]*:")


class MachineRejected(Exception):
    def __init__(
        self, status: int, code: str, info: str = "", extra: dict[str, Any] | None = None
    ) -> None:
        super().__init__(code)
        self.status, self.code, self.info = status, code, info
        self.extra = extra or {}

    def body(self) -> dict[str, Any]:
        return {"detail": self.code, "info": self.info, **self.extra}


@dataclass(frozen=True)
class Context:
    """Con qué se valida: el catálogo y los transforms en uso."""

    catalog: CatalogService
    transforms: Transforms


def invalid(problems: list[Problem]) -> MachineRejected:
    return MachineRejected(
        422,
        "machine_invalid",
        "la machine tiene problemas",
        {"problems": [p.to_dict() for p in problems]},
    )


def load_custom(text_: str, ctx: Context) -> MachineDef:
    """Carga y valida un YAML de machine propia, o lanza 422 con todos los problemas."""
    try:
        defn = load_machine(text_, source=CUSTOM_SOURCE)
    except MachineError as exc:
        raise invalid(exc.problems) from None
    problems = blocking(check(defn, ctx.catalog, ctx.transforms).problems)
    if problems:
        raise invalid(problems)
    return defn


def ensure_writer(user: User) -> None:
    if user.role not in WRITE_ROLES:
        raise MachineRejected(403, "forbidden")


async def _own(db: AsyncSession, reg: MachineRegistry, user: User, ref: str) -> Machine:
    """La machine propia que `user` puede cambiar, bloqueada hasta el commit."""
    ensure_writer(user)
    machine_id = parse_custom_ref(ref)
    if machine_id is None:
        if ref in reg.packaged():
            raise MachineRejected(409, "machine_readonly", "las machines de paquete no se editan")
        raise MachineRejected(404, "not_found")
    row = await db.get(Machine, machine_id, with_for_update=True)
    if row is None:
        raise MachineRejected(404, "not_found")
    if row.created_by != user.id and user.role != "admin":
        raise MachineRejected(403, "forbidden")
    return row


async def _check_quota(db: AsyncSession, user: User) -> None:
    """Tope de 200 por usuario. El cerrojo consultivo pone en fila las altas del mismo usuario."""
    lock = text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))")
    await db.execute(lock, {"k": f"machines:{user.id}"})
    count = await db.scalar(
        select(func.count()).select_from(Machine).where(Machine.created_by == user.id)
    )
    if int(count or 0) >= MAX_CUSTOM_PER_USER:
        raise MachineRejected(409, "quota_exceeded", str(MAX_CUSTOM_PER_USER))


def _sha(text_: str) -> str:
    return hashlib.sha256(text_.encode()).hexdigest()


async def _insert(db: AsyncSession, user: User, text_: str, defn: MachineDef) -> Machine:
    row = Machine(
        id=uuid.uuid4(),
        name=defn.display_name,
        yaml=text_,
        definition=dict(defn.raw),
        contract=CONTRACT_VERSION,
        version=1,
        created_by=user.id,
    )
    db.add(row)
    await db.flush()
    return row


async def create(db: AsyncSession, ctx: Context, user: User, text_: str) -> Machine:
    ensure_writer(user)
    defn = await asyncio.to_thread(load_custom, text_, ctx)
    await _check_quota(db, user)
    row = await _insert(db, user, text_, defn)
    record(
        db,
        actor=user.username,
        action="machine.created",
        target=custom_ref(row.id),
        details={"name": row.name, "sha256": _sha(text_)},
    )
    return row


async def update(
    db: AsyncSession,
    reg: MachineRegistry,
    ctx: Context,
    user: User,
    ref: str,
    text_: str,
    version: int,
) -> Machine:
    row = await _own(db, reg, user, ref)
    if row.version != version:
        raise MachineRejected(
            409, "version_conflict", "la machine cambió", {"version": row.version}
        )
    defn = await asyncio.to_thread(load_custom, text_, ctx)
    row.name, row.yaml, row.definition = defn.display_name, text_, dict(defn.raw)
    row.contract = CONTRACT_VERSION
    row.version += 1
    row.updated_at = datetime.now(UTC)
    record(
        db,
        actor=user.username,
        action="machine.updated",
        target=ref,
        details={"name": row.name, "version": row.version, "sha256": _sha(text_)},
    )
    await db.flush()
    return row


async def remove(db: AsyncSession, reg: MachineRegistry, user: User, ref: str) -> None:
    """Borra la machine y sus activaciones de triggers (ya no podrían correr). Sus programaciones
    no se borran: quien llama las detiene con `machine_missing` y aviso (F5-18,
    `schedule_fire.stop_for_machine`). Lo que está en marcha sigue con su definición congelada."""
    row = await _own(db, reg, user, ref)
    triggers = await db.execute(delete(GraphTrigger).where(GraphTrigger.machine_ref == ref))
    schedules = await db.scalar(
        select(func.count()).select_from(MachineSchedule).where(MachineSchedule.machine_ref == ref)
    )
    await db.delete(row)
    record(
        db,
        actor=user.username,
        action="machine.deleted",
        target=ref,
        details={
            "name": row.name,
            "triggers": getattr(triggers, "rowcount", 0),
            "schedules": schedules or 0,
        },
    )


def without_id(text_: str, defn: MachineDef) -> str:
    """El YAML sin su `id` (para una copia propia). Quita la línea `id: …` de primer nivel si
    está en una sola línea; si no, vuelve a escribir el documento (se pierden los comentarios)."""
    if "id" not in defn.raw:
        return text_
    mark = defn.marks.get("id")
    if mark is not None and mark.key_col == 1 and mark.line == mark.key_line:
        lines = text_.splitlines(keepends=True)
        i = mark.key_line - 1
        if i < len(lines) and _ID_LINE.match(lines[i]):
            candidate = "".join(lines[:i] + lines[i + 1 :])
            try:
                if "id" not in load_machine(candidate, source=CUSTOM_SOURCE).raw:
                    return candidate
            except MachineError:
                pass
    data = {k: v for k, v in defn.raw.items() if k != "id"}
    return yaml.safe_dump(data, allow_unicode=True, sort_keys=False)


async def duplicate(
    db: AsyncSession, reg: MachineRegistry, ctx: Context, user: User, ref: str
) -> Machine:
    """Copia propia editable de cualquier machine (de paquete o propia)."""
    ensure_writer(user)
    source: MachineEntry | None = await reg.get(db, ref)
    if source is None:
        raise MachineRejected(404, "not_found")
    if source.defn is None:
        raise invalid(source.load_problems)
    text_ = await asyncio.to_thread(without_id, source.yaml, source.defn)
    defn = await asyncio.to_thread(load_custom, text_, ctx)
    await _check_quota(db, user)
    row = await _insert(db, user, text_, defn)
    record(
        db,
        actor=user.username,
        action="machine.duplicated",
        target=custom_ref(row.id),
        details={"from": ref, "name": row.name, "sha256": _sha(text_)},
    )
    return row
