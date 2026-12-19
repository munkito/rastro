"""Esquemas de las preferencias por grafo y usuario (F3b/B2) y de la búsqueda global (B3)."""

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

PREFS_MAX_BYTES = 64 * 1024

_Name = Annotated[str, StringConstraints(min_length=1, max_length=80)]
ViewletKind = Literal[
    "degree_in", "degree_out", "degree", "weight", "pagerank", "betweenness", "community", "view"
]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class SavedFilter(_Strict):
    name: _Name
    filter: dict[str, Any]


class SavedView(_Strict):
    name: _Name
    property: Annotated[str, StringConstraints(max_length=100)]
    scale: Literal["linear", "log"]
    size: bool
    color: bool


class Viewlet(_Strict):
    kind: ViewletKind
    view: str | None = None


class CollectionPrefs(_Strict):
    threshold: int = Field(default=25, ge=5, le=500)
    ungrouped: list[Annotated[str, StringConstraints(max_length=200)]] = Field(
        default_factory=list, max_length=1000
    )


class PrefsData(_Strict):
    filters: list[SavedFilter] = Field(default_factory=list, max_length=50)
    views: list[SavedView] = Field(default_factory=list, max_length=20)
    viewlet: Viewlet | None = None
    collections: CollectionPrefs = Field(default_factory=CollectionPrefs)


class PrefsOut(BaseModel):
    data: dict[str, Any]
    updated_at: datetime | None


class SearchHit(BaseModel):
    case_id: uuid.UUID
    case_name: str
    graph_id: uuid.UUID
    graph_name: str
    entity_id: uuid.UUID
    type_id: str
    value: str
    score: float


class SearchOut(BaseModel):
    results: list[SearchHit]
    truncated: bool
