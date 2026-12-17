"""Permisos por caso (docs/api/F0.md, tabla de roles)."""

import uuid

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.db.models import Case, CaseMember, Graph, User

WRITE_CASE_ROLES = {"owner", "editor"}
READ_ONLY_GLOBAL = {"viewer", "auditor"}


def parse_id(raw: str) -> uuid.UUID:
    """Un id mal formado se trata como inexistente (404), sin revelar nada."""
    try:
        return uuid.UUID(raw)
    except ValueError as exc:
        raise HTTPException(404, "not_found") from exc


async def member_role(db: AsyncSession, case_id: uuid.UUID, user_id: uuid.UUID) -> str | None:
    row = await db.scalar(
        select(CaseMember.role).where(CaseMember.case_id == case_id, CaseMember.user_id == user_id)
    )
    return row


async def load_case(
    db: AsyncSession, user: User, raw_id: str, *, for_update: bool = False
) -> tuple[Case, str | None]:
    """Devuelve el caso y el rol del usuario en él; 404 si no lo puede ver."""
    case_id = parse_id(raw_id)
    stmt = select(Case).where(Case.id == case_id)
    if for_update:
        stmt = stmt.with_for_update()
    case = await db.scalar(stmt)
    if case is None:
        raise HTTPException(404, "not_found")
    role = await member_role(db, case.id, user.id)
    if role is None and user.role != "admin":
        raise HTTPException(404, "not_found")
    return case, role


def ensure_can_write(user: User, role: str | None) -> None:
    if user.role == "admin":
        return
    if user.role in READ_ONLY_GLOBAL or role not in WRITE_CASE_ROLES:
        raise HTTPException(403, "forbidden")


def ensure_owner(user: User, role: str | None) -> None:
    if user.role == "admin":
        return
    if user.role in READ_ONLY_GLOBAL or role != "owner":
        raise HTTPException(403, "forbidden")


async def load_graph(db: AsyncSession, user: User, raw_id: str) -> tuple[Graph, str | None]:
    """El grafo y el rol del usuario en su caso; 404 si no existe o no lo puede ver."""
    graph = await db.get(Graph, parse_id(raw_id))
    if graph is None:
        raise HTTPException(404, "not_found")
    _, role = await load_case(db, user, str(graph.case_id))
    return graph, role
