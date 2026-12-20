"""Modelo de F6 · E3: servidores de transforms remotos (docs/api/remotos.md)."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from rastro_api.db.base import Base

REMOTE_KINDS = ("rastro", "trx")  # `trx` queda reservado para F6 · E4
_TS = DateTime(timezone=True)


class RemoteServer(Base):
    """Un servidor remoto. El token va cifrado (AES-256-GCM, `aad` = id) y nunca sale por la API.

    `manifest` es la parte aceptada del último manifiesto leído (normalizada); `manifest_error`,
    los avisos de esa lectura (transforms rechazados) o el motivo por el que falló.
    """

    __tablename__ = "remote_servers"
    __table_args__ = (
        CheckConstraint("kind IN ('rastro', 'trx')", name="ck_remote_servers_kind"),
        CheckConstraint("name ~ '^[a-z0-9_]{1,32}$'", name="ck_remote_servers_name"),
        Index("ix_remote_servers_created_by", "created_by"),
        Index("ix_remote_servers_package_id", "package_id"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    url: Mapped[str] = mapped_column(String(2048), nullable=False)
    token_enc: Mapped[str] = mapped_column(Text, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    manifest: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    manifest_read_at: Mapped[datetime | None] = mapped_column(_TS)
    manifest_error: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(_TS, server_default=func.now(), nullable=False)
    # paquete instalado que lo declaró (F6 · E5): se borra al desinstalarlo
    package_id: Mapped[str | None] = mapped_column(
        ForeignKey("installed_packages.id", ondelete="CASCADE")
    )
