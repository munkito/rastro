"""Modelos de F7: tokens personales del MCP y solicitudes del agente (migración 0015).

Ver SYSTEM_DESIGN.md §2.14 y §3, F7-PLAN §1.1 y §1.4 y docs/api/F7.md. El token nunca se guarda:
solo su SHA-256 (índice único, la búsqueda es por hash) y sus 12 primeros caracteres.
"""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from rastro_api.db import machine_models, models, transform_models  # noqa: F401  (FKs)
from rastro_api.db.base import Base

TOKEN_SCOPES = ("read", "read_write")
REVOKE_REASONS = ("user", "admin", "password_change", "user_disabled", "sessions_closed")
REQUEST_KINDS = ("transform", "machine")
REQUEST_STATUSES = ("pending", "approved", "rejected", "expired", "failed", "cancelled")
_TS = DateTime(timezone=True)


def _sql_in(values: tuple[str, ...]) -> str:
    return "(" + ", ".join(f"'{v}'" for v in values) + ")"


def _utcnow() -> datetime:
    return datetime.now(UTC)


class AgentToken(Base):
    """Token personal de acceso (`rst_pat_…`). Se revoca, nunca se borra (salvo con su usuario)."""

    __tablename__ = "agent_tokens"
    __table_args__ = (
        CheckConstraint(f"scope IN {_sql_in(TOKEN_SCOPES)}", name="ck_agent_tokens_scope"),
        CheckConstraint(
            f"revoked_reason IS NULL OR revoked_reason IN {_sql_in(REVOKE_REASONS)}",
            name="ck_agent_tokens_revoked_reason",
        ),
        Index("ix_agent_tokens_user_created", "user_id", "created_at"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    prefix: Mapped[str] = mapped_column(String(12), nullable=False)
    token_sha256: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    scope: Mapped[str] = mapped_column(String(16), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(_TS, nullable=False)
    # en Python (no `now()` de la transacción): se compara con la marca `valid_after:<uid>`
    created_at: Mapped[datetime] = mapped_column(
        _TS, default=_utcnow, server_default=func.now(), nullable=False
    )
    last_used_at: Mapped[datetime | None] = mapped_column(_TS)
    last_used_ip: Mapped[str | None] = mapped_column(String(64))
    revoked_at: Mapped[datetime | None] = mapped_column(_TS)
    revoked_reason: Mapped[str | None] = mapped_column(String(32))
    # `users.credential_version` al crearlo; si el usuario ya tiene otra, el token no vale
    credential_version: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )


class AgentRequest(Base):
    """Propuesta de ejecución del agente con los parámetros congelados (F7-PLAN §1.4)."""

    __tablename__ = "agent_requests"
    __table_args__ = (
        CheckConstraint(f"kind IN {_sql_in(REQUEST_KINDS)}", name="ck_agent_requests_kind"),
        CheckConstraint(f"status IN {_sql_in(REQUEST_STATUSES)}", name="ck_agent_requests_status"),
        Index("ix_agent_requests_token_id", "token_id"),
        Index("ix_agent_requests_user_created", "user_id", "created_at"),
        Index("ix_agent_requests_graph_id", "graph_id"),
        Index("ix_agent_requests_case_id", "case_id"),
        Index("ix_agent_requests_decided_by", "decided_by"),
        Index("ix_agent_requests_run_id", "run_id"),
        Index("ix_agent_requests_machine_run_id", "machine_run_id"),
        # topes de pendientes (5 por token, 20 por usuario) y barrido de caducidad
        Index(
            "ix_agent_requests_pending_token",
            "token_id",
            postgresql_where=text("status = 'pending'"),
        ),
        Index(
            "ix_agent_requests_pending_user",
            "user_id",
            postgresql_where=text("status = 'pending'"),
        ),
        Index(
            "ix_agent_requests_pending_expires",
            "expires_at",
            postgresql_where=text("status = 'pending'"),
        ),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    token_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("agent_tokens.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    graph_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("graphs.id", ondelete="CASCADE"), nullable=False
    )
    case_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("cases.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    params: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    reasons: Mapped[list[str]] = mapped_column(
        ARRAY(String(32)), default=list, server_default=text("'{}'"), nullable=False
    )
    reason_text: Mapped[str | None] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(
        String(16), default="pending", server_default=text("'pending'"), nullable=False
    )
    auto: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False
    )
    decided_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    decided_at: Mapped[datetime | None] = mapped_column(_TS)
    expires_at: Mapped[datetime] = mapped_column(_TS, nullable=False)
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("transform_runs.id", ondelete="SET NULL")
    )
    machine_run_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("machine_runs.id", ondelete="SET NULL")
    )
    error_code: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(_TS, server_default=func.now(), nullable=False)
