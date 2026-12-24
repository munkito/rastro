"""Modelos de F2: transforms, ejecuciones, caché, claves de API y evidencias (docs/F2-PLAN.md)."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    SmallInteger,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from rastro_api.db import machine_models  # noqa: F401  (registra machine_runs, FK de F5)
from rastro_api.db.base import Base

RUN_STATUSES = ("queued", "running", "done", "error", "cancelled")
_TS = DateTime(timezone=True)


def _now() -> Mapped[datetime]:
    return mapped_column(_TS, server_default=func.now(), nullable=False)


class PackageState(Base):
    """Activación de un paquete (sin fila: lo que diga `enabled_by_default` de su manifiesto)."""

    __tablename__ = "packages"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    updated_at: Mapped[datetime] = _now()


class TransformSettings(Base):
    """Ajustes globales de un transform hechos por el admin. Sin fila: los del decorador."""

    __tablename__ = "transform_settings"
    transform_id: Mapped[str] = mapped_column(String(200), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    settings: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    cache_ttl: Mapped[int | None] = mapped_column(Integer)
    timeout: Mapped[int | None] = mapped_column(Integer)
    # cuota por usuario (además de la de la clave de API, si la fuente la usa)
    user_daily_quota: Mapped[int | None] = mapped_column(Integer)
    user_monthly_quota: Mapped[int | None] = mapped_column(Integer)
    updated_at: Mapped[datetime] = _now()


class ApiKey(Base):
    """Clave de una fuente, cifrada (AES-256-GCM, `aad` = id). Sin usuario: de la organización."""

    __tablename__ = "api_keys"
    __table_args__ = (
        Index(
            "uq_api_keys_org",
            "source_id",
            unique=True,
            postgresql_where=text("owner_user_id IS NULL"),
        ),
        Index(
            "uq_api_keys_user",
            "source_id",
            "owner_user_id",
            unique=True,
            postgresql_where=text("owner_user_id IS NOT NULL"),
        ),
        Index("ix_api_keys_owner_user_id", "owner_user_id"),
        Index("ix_api_keys_created_by", "created_by"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    source_id: Mapped[str] = mapped_column(String(64), nullable=False)
    owner_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE")
    )
    ciphertext: Mapped[str] = mapped_column(Text, nullable=False)
    daily_quota: Mapped[int | None] = mapped_column(Integer)
    monthly_quota: Mapped[int | None] = mapped_column(Integer)
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()


class TransformRun(Base):
    """Una ejecución de un transform sobre una o varias entidades de un grafo."""

    __tablename__ = "transform_runs"
    __table_args__ = (
        Index("ix_transform_runs_graph_id", "graph_id"),
        Index("ix_transform_runs_case_id", "case_id"),
        Index("ix_transform_runs_created_by", "created_by"),
        Index("ix_transform_runs_machine_run_id", "machine_run_id"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    graph_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("graphs.id", ondelete="CASCADE"), nullable=False
    )
    case_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("cases.id", ondelete="CASCADE"), nullable=False
    )
    transform_id: Mapped[str] = mapped_column(String(200), nullable=False)
    transform_version: Mapped[str] = mapped_column(String(50), nullable=False)
    settings: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)  # sin secretos
    limit: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(
        Enum(*RUN_STATUSES, name="run_status"), default="queued", nullable=False
    )
    total: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    finished: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    failed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = _now()
    finished_at: Mapped[datetime | None] = mapped_column(_TS)
    # origen (F5): la ejecución de machine y su paso, o el trigger que la lanzó. `trigger_depth`
    # es la profundidad de lo que crea (0 si la lanzó una persona o una machine)
    machine_run_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("machine_runs.id", ondelete="SET NULL")
    )
    machine_step: Mapped[int | None] = mapped_column(Integer)
    trigger_depth: Mapped[int] = mapped_column(
        SmallInteger, default=0, server_default=text("0"), nullable=False
    )
    trigger_ref: Mapped[str | None] = mapped_column(String(100))


class TransformJob(Base):
    """Una entidad de entrada de una ejecución: un job de la cola."""

    __tablename__ = "transform_jobs"
    __table_args__ = (Index("ix_transform_jobs_run_id", "run_id"),)
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("transform_runs.id", ondelete="CASCADE"), nullable=False
    )
    input_entity_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    status: Mapped[str] = mapped_column(
        Enum(*RUN_STATUSES, name="run_status"), default="queued", nullable=False
    )
    cached: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    results: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error: Mapped[str | None] = mapped_column(Text)
    # F6b-1 D6 (0018): código del error (`source_quota`) y segundos de espera que dio la fuente
    error_code: Mapped[str | None] = mapped_column(String(32))
    retry_after: Mapped[int | None] = mapped_column(Integer)
    started_at: Mapped[datetime | None] = mapped_column(_TS)
    finished_at: Mapped[datetime | None] = mapped_column(_TS)


class TransformCache(Base):
    """Salida de un transform por (transform, versión, valor, settings)."""

    __tablename__ = "transform_cache"
    __table_args__ = (Index("ix_transform_cache_expires_at", "expires_at"),)
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    transform_id: Mapped[str] = mapped_column(String(200), nullable=False)
    # F8 (F8-03): caso de la consulta, para purgar su caché (la clave ya lo lleva, en hash). Las
    # filas anteriores a 0019 no lo tienen y caducan solas
    case_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("cases.id", ondelete="CASCADE"), index=True
    )
    # {"results": [...], "raws": [{"sha256", "url"}]} (antes, solo la lista de resultados)
    results: Mapped[Any] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = _now()
    expires_at: Mapped[datetime] = mapped_column(_TS, nullable=False)


class Evidence(Base):
    """Respuesta en bruto comprimida, si el caso conserva evidencias. Se borra con el grafo."""

    __tablename__ = "evidence"
    __table_args__ = (Index("ix_evidence_graph_id", "graph_id"),)
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    graph_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("graphs.id", ondelete="CASCADE"), nullable=False
    )
    run_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    body_gz: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    created_at: Mapped[datetime] = _now()


class DisclaimerAcceptance(Base):
    """Aceptación del disclaimer de un transform por un usuario. Si el texto cambia (otro hash),
    hay que volver a aceptarlo."""

    __tablename__ = "disclaimer_acceptances"
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    transform_id: Mapped[str] = mapped_column(String(200), primary_key=True)
    text_sha256: Mapped[str] = mapped_column(String(64), primary_key=True)
    accepted_at: Mapped[datetime] = _now()
