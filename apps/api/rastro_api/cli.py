"""CLI de administración: `python -m rastro_api.cli create-admin <usuario>`."""

import asyncio
import getpass
import sys

from rastro_api.core.audit.log import record
from rastro_api.core.auth.passwords import hash_password, password_problem
from rastro_api.db.base import get_db, init_engine
from rastro_api.db.models import User
from rastro_api.settings import get_settings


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


def main() -> None:
    if len(sys.argv) != 3 or sys.argv[1] != "create-admin":
        sys.exit("Uso: python -m rastro_api.cli create-admin <usuario>")
    password = getpass.getpass("Contraseña: ")
    if problem := password_problem(password):
        sys.exit(problem)
    asyncio.run(_create_admin(sys.argv[2], password))
    print("Admin creado.")


if __name__ == "__main__":
    main()
