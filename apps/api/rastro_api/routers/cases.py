"""Casos y sus miembros."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from rastro_api.core.audit.log import record
from rastro_api.core.auth.deps import DB, CurrentUser, require_roles
from rastro_api.core.cases import listing as cases_listing
from rastro_api.core.cases.access import ensure_can_write, ensure_owner, load_case, parse_id
from rastro_api.core.transforms import queue
from rastro_api.core.transforms.runs import queued_job_ids
from rastro_api.db.models import Case, CaseMember, Graph, User
from rastro_api.schemas import CaseFields, CaseOut, MemberIn, MemberOut

router = APIRouter(prefix="/api/cases", tags=["cases"])
Creator = Annotated[User, Depends(require_roles("admin", "analyst"))]
Limit = Annotated[int, Query(ge=1, le=500)]
Offset = Annotated[int, Query(ge=0, le=1_000_000)]
MAX_CASES_PER_USER = 1000


def _out(case: Case, role: str | None) -> CaseOut:
    out = CaseOut.model_validate(case)
    out.my_role = role  # type: ignore[assignment]
    return out


@router.get("", response_model=list[CaseOut])
async def list_cases(
    user: CurrentUser, db: DB, limit: Limit = 100, offset: Offset = 0
) -> list[CaseOut]:
    rows = await cases_listing.list_cases(db, user, limit=limit, offset=offset)
    return [_out(case, role) for case, role in rows]


@router.post("", response_model=CaseOut, status_code=201)
async def create_case(body: CaseFields, user: Creator, db: DB) -> CaseOut:
    # Cuota por usuario: se bloquea su fila para que altas simultáneas no la superen.
    await db.execute(select(User.id).where(User.id == user.id).with_for_update())
    owned = await db.scalar(
        select(func.count()).select_from(Case).where(Case.created_by == user.id)
    )
    if (owned or 0) >= MAX_CASES_PER_USER:
        raise HTTPException(409, "quota_exceeded")
    case = Case(**body.model_dump(), created_by=user.id)
    db.add(case)
    await db.flush()
    db.add(CaseMember(case_id=case.id, user_id=user.id, role="owner"))
    graph = Graph(case_id=case.id, name="Grafo 1")
    db.add(graph)
    record(
        db,
        actor=user.username,
        action="case.created",
        case_id=case.id,
        target=case.name,
        details={"legal_basis": case.legal_basis, "agent_access": case.agent_access},
    )
    record(db, actor=user.username, action="graph.created", case_id=case.id, target=graph.name)
    await db.commit()
    await db.refresh(case)
    return _out(case, "owner")


@router.get("/{case_id}", response_model=CaseOut)
async def get_case(case_id: str, user: CurrentUser, db: DB) -> CaseOut:
    case, role = await load_case(db, user, case_id)
    return _out(case, role)


@router.patch("/{case_id}", response_model=CaseOut)
async def update_case(case_id: str, patch: dict[str, object], user: CurrentUser, db: DB) -> CaseOut:
    case, role = await load_case(db, user, case_id, for_update=True)
    ensure_can_write(user, role)
    if case.purged_at is not None:  # F8-03: de solo lectura, también sus campos (pista 29)
        raise HTTPException(409, "case_purged")
    current = CaseFields.model_construct(**{f: getattr(case, f) for f in CaseFields.model_fields})
    try:
        merged = CaseFields.model_validate({**current.model_dump(), **patch})
    except ValidationError as exc:
        raise HTTPException(
            422, exc.errors(include_url=False, include_context=False, include_input=False)
        ) from exc
    changed = sorted(k for k in patch if k in CaseFields.model_fields)
    access_changed = "agent_access" in changed and merged.agent_access != case.agent_access
    if access_changed:
        ensure_owner(user, role)  # F7 (Q2): el acceso del agente lo decide el dueño
        record(
            db,
            actor=user.username,
            action="case.agent_access_changed",
            case_id=case.id,
            target=case.name,
            details={"agent_access": merged.agent_access},
        )
    if merged.retention_until != case.retention_until:  # F8-02: prorrogar queda auditado
        record(
            db,
            actor=user.username,
            action="case.retention_changed",
            case_id=case.id,
            target=case.name,
            details={
                "from": case.retention_until.isoformat(),
                "to": merged.retention_until.isoformat(),
            },
        )
    for field in changed:
        setattr(case, field, getattr(merged, field))
    record(
        db,
        actor=user.username,
        action="case.updated",
        case_id=case.id,
        target=case.name,
        details={"fields": changed},
    )
    await db.commit()
    return _out(case, role)


@router.delete("/{case_id}", status_code=204)
async def delete_case(
    case_id: str, confirm: str, request: Request, user: CurrentUser, db: DB
) -> None:
    case, role = await load_case(db, user, case_id)
    ensure_owner(user, role)
    if confirm != case.name:
        raise HTTPException(400, "confirm_mismatch")
    # mismo orden de bloqueo que el worker al aplicar resultados (grafo y después caso): si se
    # bloqueara antes el caso, un transform en curso y el borrado en cascada se interbloquean
    await db.execute(
        select(Graph.id).where(Graph.case_id == case.id).order_by(Graph.id).with_for_update()
    )
    still = await db.scalar(select(Case.id).where(Case.id == case.id).with_for_update())
    if still is None:  # otro borrado concurrente llegó antes
        raise HTTPException(404, "not_found")
    queued = await queued_job_ids(db, case_id=case.id)  # F24: salen también de la cola de arq
    record(db, actor=user.username, action="case.deleted", case_id=case.id, target=case.name)
    await db.delete(case)
    await db.commit()
    await queue.remove(request.app.state.arq, queued)


@router.get("/{case_id}/members", response_model=list[MemberOut])
async def list_members(case_id: str, user: CurrentUser, db: DB) -> list[MemberOut]:
    case, _ = await load_case(db, user, case_id)
    rows = (
        await db.execute(
            select(CaseMember.user_id, User.username, CaseMember.role)
            .join(User, User.id == CaseMember.user_id)
            .where(CaseMember.case_id == case.id)
            .order_by(User.username)
        )
    ).all()
    return [MemberOut(user_id=u, username=n, role=r) for u, n, r in rows]


async def _owners(db: DB, case: Case) -> list[object]:
    return list(
        (
            await db.scalars(
                select(CaseMember.user_id).where(
                    CaseMember.case_id == case.id, CaseMember.role == "owner"
                )
            )
        ).all()
    )


@router.put("/{case_id}/members/{user_id}", response_model=MemberOut)
async def set_member(
    case_id: str, user_id: str, body: MemberIn, user: CurrentUser, db: DB
) -> MemberOut:
    case, role = await load_case(db, user, case_id, for_update=True)
    ensure_owner(user, role)
    target = await db.get(User, parse_id(user_id))
    if target is None:
        raise HTTPException(404, "not_found")
    member = await db.get(CaseMember, (case.id, target.id))
    demotes_owner = member is not None and member.role == "owner" and body.role != "owner"
    if demotes_owner and len(await _owners(db, case)) <= 1:
        raise HTTPException(409, "last_owner")
    if member:
        member.role = body.role
    else:
        db.add(CaseMember(case_id=case.id, user_id=target.id, role=body.role))
    record(
        db,
        actor=user.username,
        action="case.member_set",
        case_id=case.id,
        target=target.username,
        details={"role": body.role},
    )
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(409, "conflict") from exc
    return MemberOut(user_id=target.id, username=target.username, role=body.role)


@router.delete("/{case_id}/members/{user_id}", status_code=204)
async def remove_member(case_id: str, user_id: str, user: CurrentUser, db: DB) -> None:
    case, role = await load_case(db, user, case_id, for_update=True)
    ensure_owner(user, role)
    member = await db.get(CaseMember, (case.id, parse_id(user_id)))
    if member is None:
        raise HTTPException(404, "not_found")
    if member.role == "owner" and len(await _owners(db, case)) <= 1:
        raise HTTPException(409, "last_owner")
    record(
        db,
        actor=user.username,
        action="case.member_removed",
        case_id=case.id,
        target=str(member.user_id),
    )
    await db.delete(member)
    await db.commit()
