"""Esquemas de las herramientas que escriben, proponen o exportan (docs/api/F7-mcp.md §4.6 a
§4.12). Mismas reglas que `schemas.py`: `extra="forbid"`, textos sin NUL y acotados, ids UUID."""

import uuid
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, StringConstraints, field_validator, model_validator

from rastro_api.core.agents.limits import MAX_ENTITIES_PER_ADD, MAX_ENTITIES_PER_PROPOSAL
from rastro_api.core.graph.model import BOOKMARKS, MAX_LABEL_CHARS
from rastro_mcp.schemas import NO_NUL, In, TypeId

VALUE_MAX = 1000  # valor de una entidad o de una propiedad que añade el agente
PROPS_MAX = 50
NOTE_MAX = 2000
REASON_MAX = 500
SETTINGS_MAX = 20

Text = Annotated[str, StringConstraints(max_length=VALUE_MAX, pattern=NO_NUL)]
Key = Annotated[str, StringConstraints(min_length=1, max_length=100, pattern=NO_NUL)]
Finite = Annotated[float, Field(allow_inf_nan=False)]
Scalar = bool | int | Finite | Text | None
Ref = Annotated[str, StringConstraints(min_length=1, max_length=200, pattern=NO_NUL)]
NoteText = Annotated[str, StringConstraints(min_length=1, max_length=NOTE_MAX, pattern=NO_NUL)]
Bookmark = Literal[BOOKMARKS]  # type: ignore[valid-type]


def _unique(ids: list[uuid.UUID]) -> list[uuid.UUID]:
    if len(set(ids)) != len(ids):
        raise ValueError("ids repetidos")
    return ids


# --- add_entities / add_link / annotate --------------------------------------------------------


class NewEntityIn(In):
    type_id: TypeId
    value: Annotated[str, StringConstraints(min_length=1, max_length=VALUE_MAX, pattern=NO_NUL)]
    properties: Annotated[dict[Key, Scalar], Field(max_length=PROPS_MAX)] | None = None


class AddEntitiesIn(In):
    graph_id: uuid.UUID
    entities: Annotated[list[NewEntityIn], Field(min_length=1, max_length=MAX_ENTITIES_PER_ADD)]
    op_id: uuid.UUID | None = None


class AddedEntity(BaseModel):
    index: int
    id: uuid.UUID
    merged: bool
    merged_existing: bool
    ignored_properties: list[str]


class AddEntitiesOut(BaseModel):
    entities: list[AddedEntity]
    version: int


class AddLinkIn(In):
    graph_id: uuid.UUID
    source_id: uuid.UUID
    target_id: uuid.UUID
    label: Annotated[str, StringConstraints(max_length=MAX_LABEL_CHARS, pattern=NO_NUL)] = ""
    op_id: uuid.UUID | None = None


class AddLinkOut(BaseModel):
    link_id: uuid.UUID
    version: int


class AnnotateIn(In):
    graph_id: uuid.UUID
    entity_id: uuid.UUID
    note: NoteText | None = None
    bookmark: Bookmark | None = None  # `null` explícito: quitar el marcador

    @model_validator(mode="after")
    def note_or_bookmark(self) -> "AnnotateIn":
        if self.note is None and "bookmark" not in self.model_fields_set:
            raise ValueError("hace falta note o bookmark")
        return self


class UntrustedNote(BaseModel):
    note: str


class AnnotateOut(BaseModel):
    entity_id: uuid.UUID
    bookmark: str | None
    untrusted: UntrustedNote
    version: int


# --- export_graph ------------------------------------------------------------------------------


class ExportIn(In):
    graph_id: uuid.UUID
    format: Annotated[str, StringConstraints(min_length=1, max_length=64, pattern=r"^[a-z0-9_.]+$")]


class ExportOut(BaseModel):
    graph_id: uuid.UUID
    format: str
    filename: str
    mime_type: str
    uri: str
    encoding: Literal["text", "base64"]
    bytes: int
    sha256: str
    entities: int
    links: int


# --- run_transform / run_machine / get_agent_request -------------------------------------------


EntityIds = Annotated[list[uuid.UUID], Field(min_length=1, max_length=MAX_ENTITIES_PER_PROPOSAL)]
Reason = Annotated[str, StringConstraints(max_length=REASON_MAX, pattern=NO_NUL)]


class RunTransformIn(In):
    graph_id: uuid.UUID
    transform_id: Ref
    entity_ids: EntityIds
    limit: Literal[12, 50, 256] = 12
    settings: Annotated[dict[Key, Scalar], Field(max_length=SETTINGS_MAX)] | None = None
    reason: Reason | None = None

    _ids = field_validator("entity_ids")(_unique)


class RunTransformOut(BaseModel):
    request_id: uuid.UUID
    status: Literal["running", "pending_approval"]
    run_id: uuid.UUID | None = None
    approve_url: str | None = None
    expires_at: str | None = None
    reasons: list[str]
    message: str


class RunMachineIn(In):
    graph_id: uuid.UUID
    machine_ref: Ref
    entity_ids: EntityIds
    reason: Reason | None = None

    _ids = field_validator("entity_ids")(_unique)


class ConfirmStep(BaseModel):
    path: Any
    transform_id: str
    reasons: list[str]


class MachineDisclaimer(BaseModel):
    transform_id: str
    text: str


class RunMachineOut(BaseModel):
    request_id: uuid.UUID
    status: Literal["pending_approval"]
    approve_url: str
    expires_at: str
    confirm_steps: list[ConfirmStep]
    disclaimers: list[MachineDisclaimer]
    message: str


class GetRequestIn(In):
    request_id: uuid.UUID


class RunState(BaseModel):
    id: uuid.UUID
    status: str
    finished: int
    failed: int
    new_entities: int


class MachineRunState(BaseModel):
    id: uuid.UUID
    status: str
    step_index: int
    waiting_user: bool


class GetRequestOut(BaseModel):
    request_id: uuid.UUID
    kind: Literal["transform", "machine"]
    status: str
    error_code: str | None
    expires_at: str | None
    decided_at: str | None
    retry_after_seconds: int
    run: RunState | None = None
    machine_run: MachineRunState | None = None
