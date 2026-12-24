"""Modelos del grafo (F1): registro de operaciones y tablas materializadas.

Ver SYSTEM_DESIGN.md §3 y docs/api/F1.md. `entities` y `links` solo se escriben a partir de los
`effects` de `graph_ops` (`core/graph/store.py`), así que se pueden reconstruir desde el registro.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Double,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from rastro_api.db.base import Base

_TS = DateTime(timezone=True)


def _graph_fk() -> Mapped[uuid.UUID]:
    return mapped_column(ForeignKey("graphs.id", ondelete="CASCADE"), nullable=False)


class GraphOp(Base):
    """Append-only: un trigger rechaza UPDATE y TRUNCATE, y DELETE salvo al borrar su grafo."""

    __tablename__ = "graph_ops"
    __table_args__ = (UniqueConstraint("graph_id", "op_id", name="uq_graph_ops_op_id"),)
    graph_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("graphs.id", ondelete="CASCADE"), primary_key=True
    )
    seq: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    op_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    type: Mapped[str] = mapped_column(String(32), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    effects: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    author: Mapped[str] = mapped_column(String(64), nullable=False)
    author_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[datetime] = mapped_column(_TS, server_default=func.now(), nullable=False)


class Entity(Base):
    __tablename__ = "entities"
    __table_args__ = (
        # md5: un value_norm de 2.048 caracteres multibyte no cabe en una entrada de btree.
        Index("ix_entities_graph_norm", "graph_id", func.md5("value_norm")),
        # búsqueda global (F3b/B3): `%` y `ILIKE` sobre value_norm usan este índice trigram
        Index(
            "ix_entities_value_norm_trgm",
            "value_norm",
            postgresql_using="gin",
            postgresql_ops={"value_norm": "gin_trgm_ops"},
        ),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    graph_id: Mapped[uuid.UUID] = _graph_fk()
    type_id: Mapped[str] = mapped_column(String(100), nullable=False)
    value: Mapped[str] = mapped_column(Text, nullable=False)
    value_norm: Mapped[str] = mapped_column(Text, nullable=False)
    properties: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    display_overrides: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    weight: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    bookmark: Mapped[str | None] = mapped_column(String(10))
    note: Mapped[str] = mapped_column(Text, nullable=False)
    overlays: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    pinned: Mapped[bool] = mapped_column(Boolean, nullable=False)
    x: Mapped[float] = mapped_column(Double, nullable=False)
    y: Mapped[float] = mapped_column(Double, nullable=False)
    created_by: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(_TS, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(_TS, nullable=False)
    provenance: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)


class Link(Base):
    __tablename__ = "links"
    __table_args__ = (
        # Diferida: dentro de una transacción un enlace puede ocupar el hueco que deja otro.
        UniqueConstraint(
            "graph_id",
            "source_id",
            "target_id",
            "label",
            name="uq_links_triple",
            deferrable=True,
            initially="DEFERRED",
        ),
        Index("ix_links_target", "target_id"),
        # sin él, borrar entidades recorre `links` entero por cada una (cascada de la FK)
        Index("ix_links_source", "source_id"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    graph_id: Mapped[uuid.UUID] = _graph_fk()
    source_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("entities.id", ondelete="CASCADE"), nullable=False
    )
    target_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("entities.id", ondelete="CASCADE"), nullable=False
    )
    label: Mapped[str] = mapped_column(String(200), nullable=False)
    properties: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    direction: Mapped[str] = mapped_column(String(10), nullable=False)
    style: Mapped[str] = mapped_column(String(10), nullable=False)
    thickness: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    color: Mapped[str | None] = mapped_column(String(9))
    count: Mapped[int] = mapped_column(Integer, nullable=False)
    manual: Mapped[bool] = mapped_column(Boolean, nullable=False)
    provenance: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)


class EntityHistory(Base):
    """Valores `loose` sustituidos al fusionar (F1.md §4, regla 4)."""

    __tablename__ = "entity_history"
    __table_args__ = (Index("ix_entity_history_graph_id", "graph_id"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    graph_id: Mapped[uuid.UUID] = _graph_fk()
    entity_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    property: Mapped[str] = mapped_column(String(64), nullable=False)
    old_value: Mapped[Any] = mapped_column(JSONB, nullable=True)
    replaced_at: Mapped[datetime] = mapped_column(_TS, nullable=False)
    op_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)


class Provenance(Base):
    """Una fila por aportación de un transform (se escriben desde F2). Inmutables."""

    __tablename__ = "provenance"
    __table_args__ = (Index("ix_provenance_subject", "graph_id", "subject_id"),)
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    graph_id: Mapped[uuid.UUID] = _graph_fk()
    subject_kind: Mapped[str] = mapped_column(String(8), nullable=False)
    subject_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    transform_id: Mapped[str] = mapped_column(String(200), nullable=False)
    transform_version: Mapped[str] = mapped_column(String(50), nullable=False)
    run_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    input_entity_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    parameters: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    executed_by: Mapped[str] = mapped_column(String(64), nullable=False)
    executed_at: Mapped[datetime] = mapped_column(_TS, nullable=False)
    source_name: Mapped[str] = mapped_column(String(200), nullable=False)
    source_url: Mapped[str | None] = mapped_column(Text)
    raw_response_sha256: Mapped[str | None] = mapped_column(String(64))
    raw_response_ref: Mapped[str | None] = mapped_column(Text)
    # F6b-1 D5 (0018): atribución de la fuente de esta aportación; OSV añade la del registro
    attribution: Mapped[str | None] = mapped_column(String(500))


class GraphPrefs(Base):
    """Preferencias de un usuario en un grafo (F3b/B2): filtros, vistas, viewlet y colecciones.

    No es parte del grafo: no genera operaciones, procedencia ni auditoría.
    """

    __tablename__ = "graph_prefs"
    __table_args__ = (Index("ix_graph_prefs_user_id", "user_id"),)
    graph_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("graphs.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    data: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(_TS, server_default=func.now(), nullable=False)


class GraphOpRedaction(Base):
    """Ids de entidad o enlace purgados por retención (F8-03, migración 0020): el trigger de
    `graph_ops` solo deja tachar sus valores en el registro. Solo ids y fecha."""

    __tablename__ = "graph_ops_redactions"
    graph_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("graphs.id", ondelete="CASCADE"), primary_key=True
    )
    subject_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    redacted_at: Mapped[datetime] = mapped_column(_TS, server_default=func.now(), nullable=False)
