"""Permisos de las herramientas: los de la API (`core/cases/access.py`) más el interruptor por caso
del acceso del agente (F7-PLAN Q2: `cases.agent_access`, desactivado por defecto).

La regla del interruptor es una sola, `core/agents/requests.py::agent_allowed`. Para las
herramientas que leen, un caso con el acceso apagado no existe: no aparece en `list_cases` ni en
la búsqueda, y sus grafos y entidades dan `not_found`, igual que lo ajeno. Las que escriben o
proponen dan `agent_access_disabled` a quien sí es miembro (docs/api/F7.md §5), para que el
agente sepa que debe pedírselo al dueño del caso.
"""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.agents import requests
from rastro_api.core.cases.access import ensure_can_write, load_graph
from rastro_api.db.models import Case, Graph, User
from rastro_mcp.envelope import ToolFail


def agent_allowed(case: Case) -> bool:
    """El caso admite al agente (lo decide el núcleo, una sola regla)."""
    return requests.agent_allowed(case)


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


async def graph_for_write(db: AsyncSession, user: User, graph_id: uuid.UUID) -> tuple[Graph, Case]:
    """Grafo y caso donde escribe una herramienta: `not_found` si no es miembro,
    `agent_access_disabled` si el caso no admite al agente, `forbidden` sin rol para escribir y
    `case_closed` si el caso está cerrado (el mismo orden que `requests.propose_*`)."""
    graph, role = await load_graph(db, user, str(graph_id))
    case = await db.get(Case, graph.case_id)
    if case is None:
        raise ToolFail("not_found")
    if not agent_allowed(case):
        raise ToolFail("agent_access_disabled")
    ensure_can_write(user, role)
    if case.purged_at is not None:  # purgado por retención (F8-03)
        raise ToolFail("case_purged")
    if case.status != "open":
        raise ToolFail("case_closed")
    return graph, case
