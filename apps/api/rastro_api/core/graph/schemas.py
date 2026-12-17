"""Esquemas de entrada de `POST /api/graphs/{gid}/ops` (docs/api/F1.md §3)."""

import math
import uuid
from typing import Annotated, Any, Literal

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    Strict,
    field_validator,
)
from pydantic_core import PydanticCustomError

from rastro_api.core.graph.model import (
    BOOKMARKS,
    DIRECTIONS,
    MAX_COORD,
    MAX_DELETE_IDS,
    MAX_ITEMS_PER_OP,
    MAX_LABEL_CHARS,
    MAX_MOVE_POSITIONS,
    MAX_NOTE_CHARS,
    MAX_OPS_PER_REQUEST,
    MAX_OVERLAYS,
    MAX_VALUE_CHARS,
    OVERLAY_KINDS,
    OVERLAY_POSITIONS,
    STYLES,
)
from rastro_api.core.jsonlimits import MAX_VALUE_DEPTH, value_depth

Bookmark = Literal[BOOKMARKS] | None  # type: ignore[valid-type]
Ref = Annotated[str, Field(min_length=1, max_length=100)]
TypeId = Annotated[str, Field(min_length=1, max_length=100)]
Value = Annotated[str, Field(min_length=1, max_length=MAX_VALUE_CHARS)]
Note = Annotated[str, Field(max_length=MAX_NOTE_CHARS)]
Weight = Annotated[int, Field(ge=0, le=100)]
Label = Annotated[str, Field(max_length=MAX_LABEL_CHARS)]
# `#rgb`, `#rgba`, `#rrggbb` o `#rrggbbaa` (el motor de `pattern` no acepta `\n` antes del `$`).
Color = Annotated[str, Field(pattern=r"^#(?:[0-9A-Fa-f]{3,4}|[0-9A-Fa-f]{6}|[0-9A-Fa-f]{8})$")]
Thickness = Annotated[int, Field(ge=1, le=10)]
MAX_VERSION = 2**63 - 1  # BIGINT de PostgreSQL
# Las operaciones se validan en modo estricto; las fechas y los UUID llegan como texto en el JSON.
Lax = Strict(False)


def _shallow(props: dict[str, Any]) -> dict[str, Any]:
    """Cada valor con `MAX_VALUE_DEPTH` niveles de anidamiento como mucho."""
    if any(value_depth(v) > MAX_VALUE_DEPTH for v in props.values()):
        raise PydanticCustomError(
            "json_too_deep",
            "Un valor tiene más de {limit} niveles de anidamiento",
            {"limit": MAX_VALUE_DEPTH},
        )
    return props


Props = Annotated[dict[str, Any], Field(max_length=100), AfterValidator(_shallow)]


def _coord(v: float) -> float:
    if not math.isfinite(v) or abs(v) > MAX_COORD:
        raise ValueError("Coordenada fuera de rango")
    return v


class In(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Overlay(In):
    kind: Literal[OVERLAY_KINDS]  # type: ignore[valid-type]
    position: Literal[OVERLAY_POSITIONS]  # type: ignore[valid-type]
    value: Annotated[str, Field(max_length=200)]


Overlays = Annotated[list[Overlay], Field(max_length=MAX_OVERLAYS)]


class NewEntity(In):
    tmp_id: Ref
    type_id: TypeId
    value: Value
    properties: Props | None = None
    x: float = 0.0
    y: float = 0.0
    note: Note = ""
    weight: Weight = 0
    bookmark: Bookmark = None

    _xy = field_validator("x", "y")(_coord)


class EntitySet(In):
    value: Value | None = None
    type_id: TypeId | None = None
    properties: Props | None = None
    display_overrides: Props | None = None
    weight: Weight | None = None
    bookmark: Bookmark = None
    note: Note | None = None
    overlays: Overlays | None = None
    pinned: bool | None = None

    @field_validator("value", "type_id", "properties", "display_overrides", "weight", "note")
    @classmethod
    def not_null(cls, v: Any) -> Any:
        if v is None:
            raise ValueError("No puede ser null")
        return v

    @field_validator("overlays", "pinned")
    @classmethod
    def not_null2(cls, v: Any) -> Any:
        if v is None:
            raise ValueError("No puede ser null")
        return v


class NewLink(In):
    tmp_id: Ref
    source_id: Ref
    target_id: Ref
    label: Label = ""
    direction: Literal[DIRECTIONS] = "forward"  # type: ignore[valid-type]
    style: Literal[STYLES] = "solid"  # type: ignore[valid-type]
    thickness: Thickness = 1
    color: Color | None = None
    properties: Props | None = None


class LinkSet(In):
    label: Label | None = None
    direction: Literal[DIRECTIONS] | None = None  # type: ignore[valid-type]
    style: Literal[STYLES] | None = None  # type: ignore[valid-type]
    thickness: Thickness | None = None
    color: Color | None = None
    properties: Props | None = None

    @field_validator("label", "direction", "style", "thickness", "properties")
    @classmethod
    def not_null(cls, v: Any) -> Any:
        if v is None:
            raise ValueError("No puede ser null")
        return v


class Position(In):
    id: Ref
    x: float
    y: float

    _xy = field_validator("x", "y")(_coord)


class ProvenanceRef(BaseModel):
    """En `restore` solo cuenta el id: el contenido sale de la tabla `provenance`."""

    model_config = ConfigDict(extra="allow")
    id: Ref


class FullEntity(NewEntity):
    """Una `Entity` tal como la devuelve el servidor (para `restore`)."""

    tmp_id: Ref | None = None  # type: ignore[assignment]
    id: Ref
    value_norm: str | None = None
    display_overrides: Props | None = None
    overlays: Overlays | None = None
    pinned: bool = False
    created_by: Annotated[str, Field(max_length=64)] | None = None
    created_at: Annotated[AwareDatetime, Lax] | None = None
    updated_at: Annotated[AwareDatetime, Lax] | None = None
    provenance: Annotated[list[ProvenanceRef], Field(max_length=1000)] = []


class FullLink(NewLink):
    tmp_id: Ref | None = None  # type: ignore[assignment]
    id: Ref
    count: Annotated[int, Field(ge=1, le=1_000_000_000)] = 1
    manual: bool = True
    provenance: Annotated[list[ProvenanceRef], Field(max_length=1000)] = []


class AddEntities(In):
    entities: Annotated[list[NewEntity], Field(min_length=1, max_length=MAX_ITEMS_PER_OP)]


class UpdateEntity(In):
    id: Ref
    set: EntitySet


class Delete(In):
    entity_ids: Annotated[list[Ref], Field(max_length=MAX_DELETE_IDS)] = []
    link_ids: Annotated[list[Ref], Field(max_length=MAX_DELETE_IDS)] = []


class AddLinks(In):
    links: Annotated[list[NewLink], Field(min_length=1, max_length=MAX_ITEMS_PER_OP)]


class UpdateLink(In):
    id: Ref
    set: LinkSet


class Move(In):
    positions: Annotated[list[Position], Field(max_length=MAX_MOVE_POSITIONS)]


class Restore(In):
    entities: Annotated[list[FullEntity], Field(max_length=MAX_ITEMS_PER_OP)] = []
    links: Annotated[list[FullLink], Field(max_length=MAX_ITEMS_PER_OP)] = []


class _Op(In):
    op_id: Annotated[uuid.UUID, Lax]


class AddEntitiesOp(_Op):
    type: Literal["add_entities"]
    payload: AddEntities


class UpdateEntityOp(_Op):
    type: Literal["update_entity"]
    payload: UpdateEntity


class DeleteOp(_Op):
    type: Literal["delete"]
    payload: Delete


class AddLinksOp(_Op):
    type: Literal["add_links"]
    payload: AddLinks


class UpdateLinkOp(_Op):
    type: Literal["update_link"]
    payload: UpdateLink


class MoveOp(_Op):
    type: Literal["move"]
    payload: Move


class RestoreOp(_Op):
    type: Literal["restore"]
    payload: Restore


Op = Annotated[
    AddEntitiesOp | UpdateEntityOp | DeleteOp | AddLinksOp | UpdateLinkOp | MoveOp | RestoreOp,
    Field(discriminator="type"),
]


class OpsIn(In):
    base_version: Annotated[int, Field(ge=0, le=MAX_VERSION)]
    ops: Annotated[list[Op], Field(min_length=1, max_length=MAX_OPS_PER_REQUEST)]

    def payload_of(self, index: int) -> dict[str, Any]:
        """El `payload` tal como se aplica y se guarda: solo los campos enviados."""
        return self.ops[index].payload.model_dump(mode="json", exclude_unset=True)
