"""Administración de la retención (F8 · D1; docs/api/F8.md): casos vencidos y purga a mano.
Solo `admin`; la purga pide CSRF y confirmación con el nombre del caso, como borrar un caso.

La lógica y la auditoría están en `core/cases/purge.py` y `core/cases/retention.py`.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from rastro_api.core.auth.deps import DB, require_roles
from rastro_api.core.cases import retention
from rastro_api.core.cases.access import parse_id
from rastro_api.core.cases.purge import PurgeRefused, purge_case
from rastro_api.core.catalog.generation import CatalogChanged
from rastro_api.core.packages.runtime import refresh_state
from rastro_api.db.models import Case, User
from rastro_api.logging_setup import log
from rastro_api.schemas import utc_today
from rastro_api.settings import get_settings

router = APIRouter(prefix="/api/admin/retention", tags=["admin"])
Admin = Annotated[User, Depends(require_roles("admin"))]
Confirm = Annotated[str, Query(min_length=1, max_length=200)]
STATUS = {"not_found": 404, "already_purged": 409, "not_expired": 409, "not_due": 409}


@router.get("")
async def list_expired(user: Admin, db: DB) -> dict[str, Any]:
    grace = get_settings().retention_grace_days
    items = await retention.expired_cases(db, utc_today(), grace_days=grace)
    return {"grace_days": grace, "items": [i.as_dict() for i in items]}


@router.post("/{case_id}/purge")
async def purge(case_id: str, confirm: Confirm, request: Request, user: Admin, db: DB) -> Any:
    cid = parse_id(case_id)
    case = await db.get(Case, cid)
    if case is None:
        raise HTTPException(404, "not_found")
    if confirm != case.name:
        raise HTTPException(400, "confirm_mismatch")
    actor = user.username
    for attempt in range(2):
        try:
            counts = await purge_case(
                db, cid, catalog=request.app.state.catalog, today=utc_today(),
                actor=actor, actor_kind="user", trigger="manual",
            )  # fmt: skip
            await db.commit()
        except CatalogChanged as exc:
            await db.rollback()
            if attempt:
                raise HTTPException(409, "catalog_changed") from exc
            await refresh_state(request.app.state, force=True)
            continue
        except PurgeRefused as exc:
            await db.rollback()
            raise HTTPException(STATUS[exc.code], exc.code) from exc
        log.info("retention.purged", case_id=str(cid), **counts)
        return counts
    raise HTTPException(409, "catalog_changed")  # pragma: no cover
