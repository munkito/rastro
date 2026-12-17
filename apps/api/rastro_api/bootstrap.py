"""Crea el primer admin desde variables de entorno si la BD no tiene usuarios."""

from sqlalchemy import func, select

from rastro_api.core.audit.log import record
from rastro_api.core.auth.passwords import hash_password, password_problem
from rastro_api.db.base import get_db
from rastro_api.db.models import User
from rastro_api.logging_setup import log
from rastro_api.settings import get_settings


async def ensure_bootstrap_admin() -> None:
    s = get_settings()
    if not s.bootstrap_admin_user or not s.bootstrap_admin_password:
        return
    password = s.bootstrap_admin_password.get_secret_value()
    if password_problem(password):
        log.warning("bootstrap.admin_password_weak")
        return
    async for db in get_db():
        if await db.scalar(select(func.count()).select_from(User)):
            return
        db.add(
            User(
                username=s.bootstrap_admin_user, password_hash=hash_password(password), role="admin"
            )
        )
        record(
            db,
            actor="system",
            actor_kind="system",
            action="user.created",
            target=s.bootstrap_admin_user,
            details={"role": "admin", "bootstrap": True},
        )
        await db.commit()
        log.info("bootstrap.admin_created", username=s.bootstrap_admin_user)
