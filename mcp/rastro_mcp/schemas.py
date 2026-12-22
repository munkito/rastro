"""Esquemas de entrada y salida de las herramientas de lectura (docs/api/F7-mcp.md §4).

Entradas: `extra="forbid"` (se publica `additionalProperties: false`), textos sin NUL y con
longitud acotada, ids UUID. Salidas: lo que se publica como `outputSchema`; todo dato de
entidades va dentro de `untrusted`.
"""

import uuid
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

NO_NUL = r"^[^\x00]*$"
TypeId = Annotated[str, StringConstraints(min_length=1, max_length=100, pattern=NO_NUL)]
# sin longitud mínima: un cursor vacío no es uno emitido, y da `invalid_cursor` (no `invalid_input`)
CursorText = Annotated[str, StringConstraints(max_length=2048, pattern=NO_NUL)]


class In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Page(BaseModel):
    truncated: bool = False
    next_cursor: str | None = None


# --- list_cases -------------------------------------------------------------------------------


class ListCasesIn(In):
    status: Literal["open", "closed", "all"] = "open"
    cursor: CursorText | None = None
    limit: int = Field(default=50, ge=1, le=100)


class GraphRef(BaseModel):
    id: uuid.UUID
    name: str
    version: int


class CaseOut(BaseModel):
    id: uuid.UUID
    name: str
    purpose: str
    legal_basis: str
    status: str
    retention_until: str
    my_role: str | None
    graphs: list[GraphRef]


class ListCasesOut(Page):
    cases: list[CaseOut]


# --- search_entities --------------------------------------------------------------------------


class SearchIn(In):
    q: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=3, max_length=200, pattern=NO_NUL)
    ]
    case_id: uuid.UUID | None = None
    graph_id: uuid.UUID | None = None
    type_id: TypeId | None = None
    limit: int = Field(default=20, ge=1, le=50)


class UntrustedValue(BaseModel):
    value: str


class HitOut(BaseModel):
    case_id: uuid.UUID
    case_name: str
    graph_id: uuid.UUID
    graph_name: str
    entity_id: uuid.UUID
    type_id: str
    score: float
    untrusted: UntrustedValue


class SearchOut(BaseModel):
    hits: list[HitOut]
    truncated: bool = False


# --- list_transforms --------------------------------------------------------------------------


class ListTransformsIn(In):
    for_type: TypeId
    graph_id: uuid.UUID | None = None


class SettingOut(BaseModel):
    name: str
    type: str
    default: Any = None
    required: bool


class TransformOut(BaseModel):
    id: str
    display_name: str
    description: str
    inputs: list[str]
    outputs: list[str]
    settings: list[SettingOut]
    personal_data: bool
    active: bool
    needs_api_key: bool
    has_api_key: bool
    quota_used: dict[str, int]
    quota_limit: dict[str, int | None]
    needs_approval: bool
    approval_reasons: list[str]


class ListTransformsOut(BaseModel):
    transforms: list[TransformOut]


# --- get_graph_summary ------------------------------------------------------------------------


class GraphIn(In):
    graph_id: uuid.UUID


class TopEntity(BaseModel):
    id: uuid.UUID
    type_id: str
    degree: int
    untrusted: UntrustedValue


class LegalBasis(BaseModel):
    basis: str
    valid: bool


class GraphSummaryOut(BaseModel):
    graph_id: uuid.UUID
    case_id: uuid.UUID
    name: str
    version: int
    entity_count: int
    link_count: int
    entities_by_type: dict[str, int]
    links_by_label_count: int
    top_entities: list[TopEntity]
    bookmarks: int
    notes: int
    legal_basis: LegalBasis


# --- get_entity -------------------------------------------------------------------------------


class EntityIn(In):
    graph_id: uuid.UUID
    entity_id: uuid.UUID
    links_limit: int = Field(default=50, ge=0, le=100)
    cursor: CursorText | None = None


class EntityUntrusted(BaseModel):
    value: str
    properties: dict[str, Any]
    note: str


class ProvenanceUntrusted(BaseModel):
    source: str
    executed_by: str  # quién lanzó la ejecución (usuario, o `agent:<usuario>`)


class ProvenanceOut(BaseModel):
    transform_id: str
    run_id: uuid.UUID | None
    at: str
    untrusted: ProvenanceUntrusted


class NeighborUntrusted(BaseModel):
    label: str
    value: str


class NeighborOut(BaseModel):
    link_id: uuid.UUID
    direction: Literal["out", "in"]
    entity_id: uuid.UUID
    type_id: str
    untrusted: NeighborUntrusted


class EntityOut(Page):
    id: uuid.UUID
    type_id: str
    bookmark: str | None
    untrusted: EntityUntrusted
    provenance: list[ProvenanceOut]
    neighbors: list[NeighborOut]
