"""Modelos de F6b-1: conjuntos de datos (ADR 0015; SYSTEM_DESIGN.md §2.15 y §3).

- `datasets`: una fila por conjunto declarado por un paquete de `plugins/`; el estado que ve la
  administración y la generación vigente (`generation`, cargada en `generation_at`).
- `dataset_records`: los registros de cada generación (y día, en modo `daily`).
- `dataset_names`: nombre y alias normalizados (`rastro_sdk.datasets.normalize_name`) con índice
  GIN de `pg_trgm` para `ctx.datasets.search`.
- `dataset_partitions`: los días del modo `daily` (BORME) y su relleno.
"""

from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from rastro_api.db.base import Base

DATASET_STATUSES = ("idle", "running", "failed")
RECORD_KINDS = ("person", "organization", "other")
PARTITION_STATUSES = ("pending", "running", "ok", "empty", "failed")
_TS = DateTime(timezone=True)


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class Dataset(Base):
    """Estado de un conjunto. `enabled` es el interruptor propio del admin (None: vale el
    `enabled_by_default` del manifiesto); `settings`, los del admin (sin fila: los por defecto)."""

    __tablename__ = "datasets"
    __table_args__ = (
        CheckConstraint(_in("status", DATASET_STATUSES), name="ck_datasets_status"),
        CheckConstraint(
            "id ~ '^[a-z][a-z0-9_]{0,31}\\.[a-z][a-z0-9_]{0,31}$'", name="ck_datasets_id"
        ),
        Index("ix_datasets_next_refresh_at", "next_refresh_at"),
    )
    id: Mapped[str] = mapped_column(String(65), primary_key=True)
    package_id: Mapped[str] = mapped_column(String(32), nullable=False)
    enabled: Mapped[bool | None] = mapped_column(Boolean)
    settings: Mapped[dict[str, Any]] = mapped_column(
        JSONB, server_default=text("'{}'::jsonb"), nullable=False
    )
    generation: Mapped[int] = mapped_column(BigInteger, server_default=text("0"), nullable=False)
    generation_at: Mapped[datetime | None] = mapped_column(_TS)
    status: Mapped[str] = mapped_column(String(16), server_default=text("'idle'"), nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(_TS)
    records: Mapped[int] = mapped_column(BigInteger, server_default=text("0"), nullable=False)
    last_success_at: Mapped[datetime | None] = mapped_column(_TS)
    last_error: Mapped[str | None] = mapped_column(String(1000))
    last_error_at: Mapped[datetime | None] = mapped_column(_TS)
    etag: Mapped[str | None] = mapped_column(String(512))
    last_modified: Mapped[str | None] = mapped_column(String(128))
    next_refresh_at: Mapped[datetime | None] = mapped_column(_TS)
    updated_at: Mapped[datetime] = mapped_column(
        _TS, server_default=func.now(), onupdate=func.now(), nullable=False
    )


class DatasetRecordRow(Base):
    """Un registro de una generación. `partition` es el día (`AAAA-MM-DD`) en `daily` y `''` en
    `snapshot`. `data` es JSON de 16 KiB como mucho (lo valida el núcleo antes de cargar)."""

    __tablename__ = "dataset_records"
    __table_args__ = (
        UniqueConstraint(
            "dataset_id", "generation", "partition", "key", name="uq_dataset_records_key"
        ),
        CheckConstraint(_in("kind", RECORD_KINDS), name="ck_dataset_records_kind"),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    dataset_id: Mapped[str] = mapped_column(
        String(65), ForeignKey("datasets.id", ondelete="CASCADE"), nullable=False
    )
    generation: Mapped[int] = mapped_column(BigInteger, nullable=False)
    partition: Mapped[str] = mapped_column(String(10), server_default=text("''"), nullable=False)
    key: Mapped[str] = mapped_column(String(256), nullable=False)
    name: Mapped[str] = mapped_column(String(512), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    aliases: Mapped[list[str]] = mapped_column(
        ARRAY(String(512)), server_default=text("'{}'"), nullable=False
    )
    data: Mapped[dict[str, Any]] = mapped_column(
        JSONB, server_default=text("'{}'::jsonb"), nullable=False
    )


class DatasetName(Base):
    """Nombre o alias normalizado de un registro, para la búsqueda difusa con `pg_trgm`."""

    __tablename__ = "dataset_names"
    __table_args__ = (
        Index("ix_dataset_names_record_id", "record_id"),
        Index("ix_dataset_names_dataset_generation", "dataset_id", "generation"),
        Index(
            "ix_dataset_names_trgm",
            "name_norm",
            postgresql_using="gin",
            postgresql_ops={"name_norm": "gin_trgm_ops"},
        ),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    record_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("dataset_records.id", ondelete="CASCADE"), nullable=False
    )
    dataset_id: Mapped[str] = mapped_column(
        String(65), ForeignKey("datasets.id", ondelete="CASCADE"), nullable=False
    )
    generation: Mapped[int] = mapped_column(BigInteger, nullable=False)
    name_norm: Mapped[str] = mapped_column(Text, nullable=False)


class DatasetPartition(Base):
    """Un día de un conjunto `daily`: estado de su descarga y cuántos registros cargó."""

    __tablename__ = "dataset_partitions"
    __table_args__ = (
        CheckConstraint(_in("status", PARTITION_STATUSES), name="ck_dataset_partitions_status"),
    )
    dataset_id: Mapped[str] = mapped_column(
        String(65), ForeignKey("datasets.id", ondelete="CASCADE"), primary_key=True
    )
    partition: Mapped[str] = mapped_column(String(10), primary_key=True)
    status: Mapped[str] = mapped_column(
        String(16), server_default=text("'pending'"), nullable=False
    )
    records: Mapped[int] = mapped_column(Integer, server_default=text("0"), nullable=False)
    fetched_at: Mapped[datetime | None] = mapped_column(_TS)
    error: Mapped[str | None] = mapped_column(String(1000))
