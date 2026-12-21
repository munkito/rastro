"""Escritura en el registro de auditoría (append-only). Nunca recibe secretos.

Dentro de `context.agent_actor(...)` (F7), una entrada de usuario sale como `actor_kind = agent`
con `details.agent` (token y herramienta); ver `core/audit/context.py`.
"""

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.audit.context import current_agent
from rastro_api.db.models import AuditEntry

FORBIDDEN_KEYS = {"password", "new_password", "current_password", "totp", "secret", "token"}


def _clean(details: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in details.items() if k.lower() not in FORBIDDEN_KEYS}


def record(
    db: AsyncSession,
    *,
    actor: str,
    action: str,
    actor_kind: str = "user",
    case_id: uuid.UUID | None = None,
    target: str | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    """Añade la entrada a la transacción en curso; se confirma con el cambio que audita."""
    clean = _clean(details or {})
    agent = current_agent()
    if agent is not None and actor_kind == "user":
        # el contexto manda sobre un `agent` que pase quien llama: no se puede falsear
        actor_kind = "agent"
        clean["agent"] = agent.as_details()
    db.add(
        AuditEntry(
            actor=actor[:64],
            actor_kind=actor_kind,
            action=action,
            case_id=case_id,
            target=target[:128] if target else None,
            details=clean,
        )
    )
