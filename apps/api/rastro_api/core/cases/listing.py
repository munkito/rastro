"""Listado de casos visibles para un usuario (servicio compartido por REST y MCP, F7 · E2)."""

from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.db.models import Case, CaseMember, User

StatusFilter = Literal["open", "closed", "all"]


async def list_cases(
    db: AsyncSession,
    user: User,
    *,
    limit: int = 100,
    offset: int = 0,
    status: StatusFilter = "all",
    agent_only: bool = False,
) -> list[tuple[Case, str | None]]:
    """Casos de los que el usuario es miembro (un admin ve todos, con rol `None` en los ajenos),
    del más nuevo al más antiguo, con su rol en cada uno. `agent_only`: solo los que admiten al
    agente, filtrados antes de LIMIT/OFFSET (escaneo 20261222-003033, F7)."""
    stmt = select(Case, CaseMember.role).outerjoin(
        CaseMember, (CaseMember.case_id == Case.id) & (CaseMember.user_id == user.id)
    )
    if user.role != "admin":
        stmt = stmt.where(CaseMember.user_id == user.id)
    if agent_only:
        stmt = stmt.where(Case.agent_access.is_(True))
    if status != "all":
        stmt = stmt.where(Case.status == status)
    stmt = stmt.order_by(Case.created_at.desc(), Case.id).limit(limit).offset(offset)
    return [(case, role) for case, role in (await db.execute(stmt)).all()]
