"""Modelo de F4b: informes generados en el worker (docs/F4b-PLAN.md §1.2)."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    func,
    literal_column,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, column_property, deferred, mapped_column

from rastro_api.db.base import Base

REPORT_STATUSES = ("queued", "running", "done", "error")
_TS = DateTime(timezone=True)


class ReportJob(Base):
    """Un informe. La imagen se borra al generarlo y el fichero, al descargarlo o a las 24 h."""

    __tablename__ = "report_jobs"
    __table_args__ = (
        Index("ix_report_jobs_graph_id", "graph_id"),
        Index("ix_report_jobs_user_id", "user_id"),
        Index("ix_report_jobs_created_at", "created_at"),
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
    scope: Mapped[str] = mapped_column(String(16), nullable=False)
    entity_ids: Mapped[list[str] | None] = mapped_column(JSONB)
    lang: Mapped[str] = mapped_column(String(5), nullable=False)
    classification: Mapped[str] = mapped_column(String(16), nullable=False)
    # los blobs (imagen y fichero) no se traen en cada consulta: `undefer(...)` donde se usan
    image: Mapped[bytes | None] = deferred(mapped_column(LargeBinary))
    status: Mapped[str] = mapped_column(
        Enum(*REPORT_STATUSES, name="report_status"), nullable=False
    )
    progress: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    entities: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error: Mapped[str | None] = mapped_column(String(500))
    file: Mapped[bytes | None] = deferred(mapped_column(LargeBinary))
    size: Mapped[int | None] = mapped_column(BigInteger)
    sha256: Mapped[str | None] = mapped_column(String(64))
    info: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(_TS, server_default=func.now(), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(_TS)
    downloaded_at: Mapped[datetime | None] = mapped_column(_TS)
    # «hay fichero» sin traerlo; sin cargar (informe recién creado) cuenta como «no»
    has_file: Mapped[bool] = column_property(
        literal_column("(report_jobs.file IS NOT NULL)", Boolean)
    )
