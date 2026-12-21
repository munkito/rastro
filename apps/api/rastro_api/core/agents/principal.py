"""Quién llama por el MCP (F7; F7-PLAN §1.1): el usuario dueño del token, leído de la BD en
cada llamada, y el alcance del token, que solo resta permisos.

Los permisos sobre casos y grafos son los del usuario (`core/cases/access.py`); el alcance
`read` además impide toda herramienta que escribe o propone (`require_write`). El actor de
auditoría lo pone quien llama: `agent_actor(p.token.id, p.token.name, tool=...)`.
"""

from dataclasses import dataclass

from rastro_api.db.agent_models import AgentToken
from rastro_api.db.models import User


class ScopeInsufficient(Exception):
    """El token es de solo lectura y la herramienta escribe o propone."""

    code = "scope_insufficient"


@dataclass(frozen=True, slots=True)
class Principal:
    user: User
    token: AgentToken
    scope: str

    @property
    def can_write(self) -> bool:
        return self.scope == "read_write"

    def require_write(self) -> None:
        """Las herramientas que escriben o proponen lo llaman antes de hacer nada."""
        if not self.can_write:
            raise ScopeInsufficient(ScopeInsufficient.code)
