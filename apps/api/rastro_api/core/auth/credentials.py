"""Versión de credenciales del usuario (`users.credential_version`; F3 y F4 del escaneo
CLAUDE-SECURITY-20261222-003033).

Cambiar la contraseña, activar o quitar el MFA, cambiar el rol o desactivar al usuario la suben
**en la misma transacción** que el cambio. Cada sesión (Redis) y cada token del MCP guardan la
versión que leyeron junto con el hash que verificaron; si la del usuario ya es otra, no valen.
Así un login o un alta de token que leyó la contraseña o el MFA viejos justo antes del cambio
no sobrevive a él, aunque termine después de la marca `valid_after` (que se mantiene).
"""

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import set_committed_value

from rastro_api.db.models import User


async def bump(db: AsyncSession, user: User) -> int:
    """Sube la versión de `user` con un UPDATE atómico (bloquea la fila hasta el commit) y la
    deja en el objeto. No confirma: lo hace quien llama, con el cambio de credenciales."""
    new = await db.scalar(
        update(User)
        .where(User.id == user.id)
        .values(credential_version=User.credential_version + 1)
        .returning(User.credential_version)
        .execution_options(synchronize_session=False)
    )
    assert new is not None
    set_committed_value(user, "credential_version", new)
    return int(new)
