"""Modelos de F4a: importaciones en curso y plantillas de mapeo (docs/F4a-PLAN.md §1.2)."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, deferred, mapped_column

from rastro_api.db.base import Base

IMPORT_STATUSES = ("awaiting_mapping", "queued", "running", "done", "error", "cancelled")
_TS = DateTime(timezone=True)


class ImportJob(Base):
    """Una importación. El fichero (`data`) se borra al terminar, fallar o cancelarse."""

    __tablename__ = "import_jobs"
    __table_args__ = (
        Index("ix_import_jobs_graph_id", "graph_id"),
        Index("ix_import_jobs_created_at", "created_at"),
        Index("ix_import_jobs_user_id", "user_id"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    graph_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("graphs.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    username: Mapped[str] = mapped_column(String(64), nullable=False)
    format_id: Mapped[str] = mapped_column(String(64), nullable=False)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    # el fichero (hasta 50 MiB) no se trae en cada consulta: se pide con `undefer(ImportJob.data)`
    data: Mapped[bytes | None] = deferred(mapped_column(LargeBinary))
    status: Mapped[str] = mapped_column(
        Enum(*IMPORT_STATUSES, name="import_status"), nullable=False
    )
    mapping: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    options: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    # resumen: entidades creadas y fusionadas, enlaces, saltadas (con fila y motivo) y avisos
    summary: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    progress: Mapped[int] = mapped_column(Integer, nullable=False, default=0)  # 0 a 100
    error: Mapped[str | None] = mapped_column(String(500))
    seq_from: Mapped[int | None] = mapped_column(BigInteger)
    seq_to: Mapped[int | None] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(_TS, server_default=func.now(), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(_TS)


class ImportTemplate(Base):
    """Plantilla de mapeo del asistente CSV/XLSX, por usuario (50 como mucho)."""

    __tablename__ = "import_templates"
    __table_args__ = (UniqueConstraint("user_id", "name", name="uq_import_templates_user_name"),)
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    columns: Mapped[list[str]] = mapped_column(JSONB, nullable=False)  # cabeceras, para proponerla
    mapping: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        _TS, server_default=func.now(), onupdate=func.now(), nullable=False
    )
