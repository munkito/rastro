"""Modelos de datos de F0 (ver SYSTEM_DESIGN.md, sección 3)."""

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from rastro_api.db.base import Base

GLOBAL_ROLES = ("admin", "analyst", "viewer", "auditor")
CASE_ROLES = ("owner", "editor", "viewer")
LEGAL_BASES = (
    "consent",
    "legal_obligation",
    "public_interest",
    "legitimate_interest",
    "internal_security",
)
CASE_STATUSES = ("open", "closed", "archived")


def _uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)


def _created() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class User(Base):
    __tablename__ = "users"
    id: Mapped[uuid.UUID] = _uuid_pk()
    username: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    role: Mapped[str] = mapped_column(Enum(*GLOBAL_ROLES, name="global_role"), nullable=False)
    mfa_secret: Mapped[str | None] = mapped_column(Text)
    mfa_pending_secret: Mapped[str | None] = mapped_column(Text)
    locale: Mapped[str] = mapped_column(String(5), default="es", nullable=False)
    disabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # sube con cada cambio de credenciales (core/auth/credentials.py): sesiones y tokens la llevan
    credential_version: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    created_at: Mapped[datetime] = _created()


class Case(Base):
    __tablename__ = "cases"
    id: Mapped[uuid.UUID] = _uuid_pk()
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    purpose: Mapped[str] = mapped_column(Text, nullable=False)
    legal_basis: Mapped[str] = mapped_column(Enum(*LEGAL_BASES, name="legal_basis"), nullable=False)
    balancing_text: Mapped[str | None] = mapped_column(Text)
    review_date: Mapped[date | None] = mapped_column(Date)
    retention_until: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(
        Enum(*CASE_STATUSES, name="case_status"), default="open", nullable=False
    )
    tags: Mapped[list[str]] = mapped_column(ARRAY(String(50)), default=list, nullable=False)
    # conservar las respuestas en bruto de los transforms (RGPD: desactivado por defecto)
    keep_evidence: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    # F7 (Q2): el agente (MCP) puede ver y proponer en el caso. Apagado por defecto; solo su
    # dueño lo enciende
    agent_access: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    created_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id"), nullable=False, index=True
    )
    created_at: Mapped[datetime] = _created()
    # F8 (F8-03): cuándo lo purgó la retención; un caso purgado no se vuelve a purgar ni avisar
    purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CaseRetentionNotice(Base):
    """F8 (F8-02): aviso de retención ya enviado. Uno por caso, etapa (días antes del vencimiento;
    0 el día que vence) y fecha de retención: prorrogar cambia la fecha y los avisos vuelven."""

    __tablename__ = "case_retention_notices"
    case_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("cases.id", ondelete="CASCADE"), primary_key=True
    )
    stage: Mapped[int] = mapped_column(Integer, primary_key=True)
    retention_until: Mapped[date] = mapped_column(Date, primary_key=True)
    sent_at: Mapped[datetime] = _created()


class CaseMember(Base):
    __tablename__ = "case_members"
    __table_args__ = (Index("ix_case_members_user_id", "user_id"),)
    case_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("cases.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    role: Mapped[str] = mapped_column(Enum(*CASE_ROLES, name="case_role"), nullable=False)


class Graph(Base):
    __tablename__ = "graphs"
    __table_args__ = (UniqueConstraint("case_id", "name", name="uq_graph_case_name"),)
    id: Mapped[uuid.UUID] = _uuid_pk()
    case_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("cases.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    version: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    created_at: Mapped[datetime] = _created()


class AuditEntry(Base):
    """Append-only: un trigger en la BD rechaza UPDATE, DELETE y TRUNCATE."""

    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    at: Mapped[datetime] = _created()
    actor: Mapped[str] = mapped_column(String(64), nullable=False)
    actor_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    case_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), index=True)
    target: Mapped[str | None] = mapped_column(String(128))
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
