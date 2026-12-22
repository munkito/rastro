"""CLI de administración.

- `python -m rastro_api.cli create-admin <usuario>`: crea un admin (pide la contraseña).
- `python -m rastro_api.cli reset-mfa <usuario>`: borra el MFA del usuario y cierra sus sesiones.
"""

import asyncio
import getpass
import sys

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.agents import tokens as agent_tokens
from rastro_api.core.audit.log import record
from rastro_api.core.auth import credentials, sessions
from rastro_api.core.auth.passwords import hash_password, password_problem
from rastro_api.db.base import get_db, init_engine
from rastro_api.db.models import User
from rastro_api.settings import get_settings

USAGE = "Uso: python -m rastro_api.cli create-admin|reset-mfa <usuario>"


async def _create_admin(username: str, password: str) -> None:
    init_engine(get_settings().database_url)
    async for db in get_db():
        db.add(User(username=username, password_hash=hash_password(password), role="admin"))
        record(
            db,
            actor="cli",
            actor_kind="system",
            action="user.created",
            target=username,
            details={"role": "admin"},
        )
        await db.commit()


async def reset_mfa(db: AsyncSession, redis: Redis, username: str) -> bool:
    """Quita el MFA (activo y pendiente) y cierra todas las sesiones. False si no existe."""
    user = await db.scalar(select(User).where(User.username == username).with_for_update())
    if user is None:
        return False
    had_mfa = user.mfa_secret is not None
    user.mfa_secret = user.mfa_pending_secret = None
    await credentials.bump(db, user)
    record(
        db,
        actor="cli",
        actor_kind="system",
        action="auth.mfa_reset",
        target=user.username,
        details={"had_mfa": had_mfa},
    )
    await agent_tokens.revoke_all(
        db, user.id, actor="cli", actor_kind="system", reason="sessions_closed"
    )
    await db.commit()
    await sessions.destroy_all(redis, user.id)
    return True


async def _reset_mfa(username: str) -> bool:
    s = get_settings()
    init_engine(s.database_url)
    redis = Redis.from_url(s.redis_url)
    try:
        async for db in get_db():
            return await reset_mfa(db, redis, username)
    finally:
        await redis.aclose()
    return False


def main(argv: list[str] | None = None) -> None:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 2 or args[0] not in ("create-admin", "reset-mfa"):
        sys.exit(USAGE)
    command, username = args
    if command == "reset-mfa":
        if not asyncio.run(_reset_mfa(username)):
            sys.exit("El usuario no existe.")
        print("MFA borrado y sesiones cerradas.")
        return
    password = getpass.getpass("Contraseña: ")
    if problem := password_problem(password):
        sys.exit(problem)
    asyncio.run(_create_admin(username, password))
    print("Admin creado.")


if __name__ == "__main__":
    main()
