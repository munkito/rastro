"""Permisos de las herramientas: los de la API (`core/cases/access.py`) más el interruptor por caso
del acceso del agente (F7-PLAN Q2: `cases.agent_access`, que añade E3 en la migración 0016).

Mientras la columna no exista, todo caso admite al agente (`getattr(..., True)`): el código vale
antes y después de unir E3. Un caso con el acceso apagado no aparece en `list_cases` ni en la
búsqueda, y sus grafos y entidades dan `not_found`, igual que lo ajeno.
"""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.cases.access import load_graph
from rastro_api.db.models import Case, Graph, User
from rastro_mcp.envelope import ToolFail


def agent_allowed(case: Case) -> bool:
    """El caso admite al agente (sin la columna de E3, siempre)."""
    return getattr(case, "agent_access", True) is not False


async def graph_for_agent(
    db: AsyncSession, user: User, graph_id: uuid.UUID
) -> tuple[Graph, Case, str | None]:
    """El grafo, su caso y el rol del usuario; `not_found` si no lo ve o el caso no admite al
    agente. `load_graph` lanza `HTTPException(404)`, que el envoltorio traduce igual."""
    graph, role = await load_graph(db, user, str(graph_id))
    case = await db.get(Case, graph.case_id)
    if case is None or not agent_allowed(case):
        raise ToolFail("not_found")
    return graph, case, role
