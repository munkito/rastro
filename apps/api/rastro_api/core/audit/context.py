"""Actor de auditoría del agente (F7; F7-PLAN §1.5).

El MCP pone el contexto al empezar cada llamada de herramienta y la aprobación de una solicitud
al crear su ejecución. Mientras dura, `record()` marca las entradas de usuario como
`actor_kind = agent` y les añade `details.agent`, así que los servicios del núcleo se auditan
como agente sin cambiar su firma.

Es un `ContextVar`: cada tarea de asyncio tiene su copia, así que no se filtra entre peticiones
concurrentes; una tarea creada dentro del contexto lo hereda (trabaja en nombre del agente).
"""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

TOOL_MAX_CHARS = 64  # nombre de herramienta en `details.agent` (escaneo 20261222-003033, F2)


@dataclass(frozen=True, slots=True)
class AgentActor:
    token_id: uuid.UUID
    token_name: str
    tool: str | None = None
    request_id: uuid.UUID | None = None

    def as_details(self) -> dict[str, str | None]:
        """Lo que va en `details.agent` de la auditoría (nunca el token ni su hash)."""
        return {
            "token_id": str(self.token_id),
            "token_name": self.token_name[:64],
            "tool": self.tool[:TOOL_MAX_CHARS] if self.tool is not None else None,
            "request_id": str(self.request_id) if self.request_id else None,
        }


_current: ContextVar[AgentActor | None] = ContextVar("rastro_agent_actor", default=None)


def current_agent() -> AgentActor | None:
    """El actor del agente de la tarea actual, o None si no hay."""
    return _current.get()


@contextmanager
def agent_actor(
    token_id: uuid.UUID,
    token_name: str,
    *,
    tool: str | None = None,
    request_id: uuid.UUID | None = None,
) -> Iterator[AgentActor]:
    """Todo lo auditado dentro del bloque sale como agente. Se anida: el interior manda y al
    salir se restaura el de fuera (también si hay una excepción)."""
    actor = AgentActor(token_id, token_name, tool, request_id)
    reset = _current.set(actor)
    try:
        yield actor
    finally:
        _current.reset(reset)
