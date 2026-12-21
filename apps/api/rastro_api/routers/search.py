"""Búsqueda global entre los casos abiertos del usuario (F3b/B3, ADR 0009): capa HTTP.

La consulta, los filtros y la auditoría viven en `core/search/service.py` (los comparte el MCP).
"""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from pydantic import StringConstraints

from rastro_api.core.auth import ratelimit
from rastro_api.core.auth.deps import DB, CurrentUser, RedisDep
from rastro_api.core.search.service import MAX_RESULTS, like_escape, search_entities
from rastro_api.schemas_prefs import SearchOut

__all__ = ["MAX_RESULTS", "like_escape", "router"]

router = APIRouter(tags=["search"])
Q = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=3, max_length=200, pattern=r"^[^\x00]*$"),
]


@router.get("/api/search", response_model=SearchOut)
async def global_search(
    user: CurrentUser, db: DB, redis: RedisDep, q: Annotated[Q, Query()]
) -> SearchOut:
    if await ratelimit.search_attempt(redis, str(user.id)):
        raise HTTPException(429, "rate_limited")
    res = await search_entities(db, user, q)
    await db.commit()
    return SearchOut(results=res.hits, truncated=res.truncated)
