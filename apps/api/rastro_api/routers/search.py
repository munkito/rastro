"""Búsqueda global entre los casos abiertos del usuario (F3b/B3, ADR 0009).

Es la primera vía que cruza casos: solo mira casos `open` de los que el usuario es miembro, sea
cual sea su rol global (un admin que no es miembro no ve nada) y deja cada búsqueda auditada.
"""

from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import StringConstraints
from sqlalchemy import Text, and_, cast, func, or_, select

from rastro_api.core.audit.log import record
from rastro_api.core.auth import ratelimit
from rastro_api.core.auth.deps import DB, CurrentUser, RedisDep
from rastro_api.db.graph_models import Entity
from rastro_api.db.models import Case, CaseMember, Graph
from rastro_api.schemas_prefs import SearchHit, SearchOut

router = APIRouter(tags=["search"])
MAX_RESULTS = 50
Q = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=3, max_length=200, pattern=r"^[^\x00]*$"),
]


def like_escape(text: str) -> str:
    """Escapa `\\`, `%` y `_` para usar el texto como subcadena literal en un ILIKE."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


@router.get("/api/search", response_model=SearchOut)
async def global_search(
    user: CurrentUser, db: DB, redis: RedisDep, q: Annotated[Q, Query()]
) -> SearchOut:
    if await ratelimit.search_attempt(redis, str(user.id)):
        raise HTTPException(429, "rate_limited")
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
        .limit(MAX_RESULTS + 1)
    )
    rows = (await db.execute(stmt)).all()
    results = [
        SearchHit(
            case_id=case_id,
            case_name=case_name,
            graph_id=e.graph_id,
            graph_name=graph_name,
            entity_id=e.id,
            type_id=e.type_id,
            value=e.value,
            score=float(sc),
        )
        for e, graph_name, case_id, case_name, sc in rows[:MAX_RESULTS]
    ]
    cases = sorted({str(r.case_id) for r in results})
    details: dict[str, Any] = {"q": q, "results": len(results), "cases": cases}
    record(db, actor=user.username, action="search.global", details=details)
    await db.commit()
    return SearchOut(results=results, truncated=len(rows) > MAX_RESULTS)
