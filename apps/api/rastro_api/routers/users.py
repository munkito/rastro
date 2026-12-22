"""Gestión de usuarios (solo admin)."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from rastro_api.core.agents import tokens as agent_tokens
from rastro_api.core.audit.log import record
from rastro_api.core.auth import credentials, sessions
from rastro_api.core.auth.deps import DB, RedisDep, require_roles
from rastro_api.core.auth.passwords import hash_password_async
from rastro_api.core.cases.access import parse_id
from rastro_api.db.models import User
from rastro_api.routers.common import user_out
from rastro_api.schemas import UserCreateIn, UserOut, UserPatchIn, UserRef

router = APIRouter(prefix="/api/users", tags=["users"])
Admin = Annotated[User, Depends(require_roles("admin"))]


@router.get("", response_model=list[UserOut])
async def list_users(_: Admin, db: DB) -> list[UserOut]:
    users = (await db.scalars(select(User).order_by(User.username))).all()
    return [user_out(u) for u in users]


@router.get("/lookup", response_model=UserRef)
async def lookup_user(
    username: Annotated[str, Query(max_length=64)],
    _: Annotated[User, Depends(require_roles("admin", "analyst"))],
    db: DB,
) -> UserRef:
    """Para añadir miembros a un caso por nombre. Solo devuelve id y nombre."""
    user = await db.scalar(select(User).where(User.username == username, User.disabled.is_(False)))
    if user is None:
        raise HTTPException(404, "not_found")
    return UserRef(id=user.id, username=user.username)


@router.post("", response_model=UserOut, status_code=201)
async def create_user(body: UserCreateIn, admin: Admin, db: DB) -> UserOut:
    user = User(
        username=body.username,
        password_hash=await hash_password_async(body.password),
        role=body.role,
        locale=body.locale,
    )
    db.add(user)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(409, "username_taken") from exc
    record(
        db,
        actor=admin.username,
        action="user.created",
        target=user.username,
        details={"role": body.role},
    )
    await db.commit()
    await db.refresh(user)
    return user_out(user)


@router.patch("/{user_id}", response_model=UserOut)
async def update_user(
    user_id: str, body: UserPatchIn, admin: Admin, db: DB, redis: RedisDep
) -> UserOut:
    target = await db.scalar(select(User).where(User.id == parse_id(user_id)).with_for_update())
    if target is None:
        raise HTTPException(404, "not_found")
    loses_admin = target.role == "admin" and (
        (body.role is not None and body.role != "admin") or body.disabled is True
    )
    if loses_admin and target.id == admin.id:
        raise HTTPException(409, "self_change")
    if loses_admin:
        # Bloquea a todos los admins para que dos cambios simultáneos no dejen cero.
        admins = (
            await db.scalars(
                select(User.id)
                .where(User.role == "admin", User.disabled.is_(False))
                .with_for_update()
            )
        ).all()
        if len(admins) <= 1:
            raise HTTPException(409, "last_admin")
    changes = body.model_dump(exclude_none=True)
    for field, value in changes.items():
        setattr(target, field, value)
    record(db, actor=admin.username, action="user.updated", target=target.username, details=changes)
    if body.disabled or body.role is not None:
        # sesiones y tokens en vuelo con el rol o el estado viejos, fuera (F3, F4)
        await credentials.bump(db, target)
        # se cierran sus sesiones (abajo): también sus tokens del MCP (F7-02)
        reason = "user_disabled" if body.disabled else "sessions_closed"
        await agent_tokens.revoke_all(db, target.id, actor=admin.username, reason=reason)
    await db.commit()
    if body.disabled or body.role is not None:
        await sessions.destroy_all(redis, target.id)
    return user_out(target)
