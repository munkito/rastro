"""Búsqueda global entre los casos abiertos del usuario (F3b/B3, ADR 0009; filtros de F7 · E2).

Es la primera vía que cruza casos: solo mira casos `open` de los que el usuario es miembro, sea
cual sea su rol global (un admin que no es miembro no ve nada). Los filtros opcionales solo
restan: nunca amplían lo que ya permite la pertenencia. Cada búsqueda deja su entrada
`search.global` (sin confirmar: lo hace quien llama).
"""

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Text, and_, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.audit.context import current_agent
from rastro_api.core.audit.log import record
from rastro_api.db.graph_models import Entity
from rastro_api.db.models import Case, CaseMember, Graph, User
from rastro_api.schemas_prefs import SearchHit

MAX_RESULTS = 50


@dataclass(frozen=True)
class SearchResult:
    hits: list[SearchHit]
    truncated: bool


def like_escape(text: str) -> str:
    """Escapa `\\`, `%` y `_` para usar el texto como subcadena literal en un ILIKE."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


async def search_entities(
    db: AsyncSession,
    user: User,
    q: str,
    *,
    case_id: uuid.UUID | None = None,
    graph_id: uuid.UUID | None = None,
    type_id: str | None = None,
    limit: int = MAX_RESULTS,
    agent_only: bool = False,
) -> SearchResult:
    """Entidades cuyo valor o propiedades se parecen a `q` (ya validado: 3-200, sin NUL).

    `agent_only`: solo casos con el acceso del agente encendido, ya en la consulta, para que el
    tope y `truncated` no cuenten lo que el agente no ve (escaneo 20261222-003033, F6)."""
    limit = max(1, min(limit, MAX_RESULTS))
    norm = q.lower()
    pattern = f"%{like_escape(norm)}%"
    score = func.similarity(Entity.value_norm, norm).label("score")
    stmt = (
        select(Entity, Graph.name, Case.id, Case.name, score)
        .join(Graph, Graph.id == Entity.graph_id)
        .join(Case, Case.id == Graph.case_id)
        .join(CaseMember, and_(CaseMember.case_id == Case.id, CaseMember.user_id == user.id))
        .where(
            Case.status == "open",
            or_(
                Entity.value_norm.op("%")(norm),
                Entity.value_norm.ilike(pattern, escape="\\"),
                cast(Entity.properties, Text).ilike(pattern, escape="\\"),
            ),
        )
        .order_by(score.desc(), Entity.value, Entity.id)
        .limit(limit + 1)
    )
    if agent_only:
        stmt = stmt.where(Case.agent_access.is_(True))
    if case_id is not None:
        stmt = stmt.where(Case.id == case_id)
    if graph_id is not None:
        stmt = stmt.where(Graph.id == graph_id)
    if type_id is not None:
        stmt = stmt.where(Entity.type_id == type_id)
    rows = (await db.execute(stmt)).all()
    hits = [
        SearchHit(
            case_id=cid,
            case_name=case_name,
            graph_id=e.graph_id,
            graph_name=graph_name,
            entity_id=e.id,
            type_id=e.type_id,
            value=e.value,
            score=float(sc),
        )
        for e, graph_name, cid, case_name, sc in rows[:limit]
    ]
    cases = sorted({str(h.case_id) for h in hits})
    details: dict[str, Any] = {"results": len(hits), "cases": cases}
    if current_agent() is None:  # lo que busca un agente no se guarda (docs/api/F7-mcp.md §4.3)
        details["q"] = q
    record(db, actor=user.username, action="search.global", details=details)
    return SearchResult(hits=hits, truncated=len(rows) > limit)
