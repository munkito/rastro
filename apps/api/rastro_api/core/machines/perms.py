"""El autor de una ejecución de machine sigue pudiendo (F5-12): se comprueba en el worker antes
de cada paso, al lanzar y al reanudar. Corre como su autor, nunca como quien la avanza."""

from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.cases.access import READ_ONLY_GLOBAL, WRITE_CASE_ROLES, member_role
from rastro_api.core.transforms.runs import legal_basis_ok
from rastro_api.db.models import Case, User


async def can_write(db: AsyncSession, user: User | None, case: Case | None) -> bool:
    """Usuario activo con escritura en el caso (un `admin` la tiene en todos)."""
    if user is None or case is None or user.disabled:
        return False
    if user.role == "admin":
        return True
    if user.role in READ_ONLY_GLOBAL:
        return False
    return await member_role(db, case.id, user.id) in WRITE_CASE_ROLES


async def author_problem(db: AsyncSession, user: User | None, case: Case | None) -> str | None:
    """`None` si puede seguir; si no, el código de error de la ejecución."""
    if not await can_write(db, user, case):
        return "forbidden"
    assert case is not None
    if case.purged_at is not None:  # purgado por retención (F8-03)
        return "case_purged"
    if not legal_basis_ok(case):
        return "legal_basis_required"
    return None
