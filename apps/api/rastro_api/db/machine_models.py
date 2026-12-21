"""Modelos de F5: machines propias, ejecuciones, triggers por grafo, programaciones e interruptores.

Ver SYSTEM_DESIGN.md §2.13 y §3 y docs/api/F5.md. Las machines de paquete no están aquí: viven en
su paquete (`plugins/*/machines` o un paquete instalado). Las columnas de F5 de `transform_runs`
están en `transform_models.TransformRun`.
"""

import uuid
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
    SmallInteger,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from rastro_api.db import notification_models  # noqa: F401  (FK de machine_schedules)
from rastro_api.db.base import Base

MACHINE_RUN_STATUSES = (
    "queued", "running", "paused", "waiting_user", "waiting_capacity", "done", "error", "cancelled",
)  # fmt: skip
ACTIVE_RUN_STATUSES = ("queued", "running", "paused", "waiting_user", "waiting_capacity")
MACHINE_RUN_ORIGINS = ("manual", "schedule", "trigger", "agent")  # agent: F7 (solicitud aprobada)
MAX_MACHINE_YAML_BYTES = 64 * 1024
CONTRACT_VERSION = 1
_TS = DateTime(timezone=True)


def _sql_in(values: tuple[str, ...]) -> str:
    return "(" + ", ".join(f"'{v}'" for v in values) + ")"


ACTIVE_SQL = f"status IN {_sql_in(ACTIVE_RUN_STATUSES)}"
STATUS_SQL = f"status IN {_sql_in(MACHINE_RUN_STATUSES)}"


def _now() -> Mapped[datetime]:
    return mapped_column(_TS, server_default=func.now(), nullable=False)


def _false() -> Mapped[bool]:
    return mapped_column(Boolean, default=False, server_default=text("false"), nullable=False)


def _true() -> Mapped[bool]:
    return mapped_column(Boolean, default=True, server_default=text("true"), nullable=False)


def _zero() -> Mapped[int]:
    return mapped_column(Integer, default=0, server_default=text("0"), nullable=False)


class Machine(Base):
    """Una machine propia (`custom.<id>`). `yaml` es el texto del autor y `definition` el documento
    validado; `contract`, la versión del contrato con la que se validó."""

    __tablename__ = "machines"
    __table_args__ = (
        CheckConstraint(
            f"octet_length(yaml) <= {MAX_MACHINE_YAML_BYTES}", name="ck_machines_yaml_size"
        ),
        Index("ix_machines_created_by", "created_by"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    yaml: Mapped[str] = mapped_column(Text, nullable=False)
    definition: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    contract: Mapped[int] = mapped_column(
        SmallInteger, default=CONTRACT_VERSION, server_default=text("1"), nullable=False
    )
    version: Mapped[int] = mapped_column(
        Integer, default=1, server_default=text("1"), nullable=False
    )
    created_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()


class MachineRun(Base):
    """Una ejecución de una machine: máquina de estados que avanza el worker (F5-PLAN §1.2)."""

    __tablename__ = "machine_runs"
    __table_args__ = (
        CheckConstraint(STATUS_SQL, name="ck_machine_runs_status"),
        CheckConstraint(f"origin IN {_sql_in(MACHINE_RUN_ORIGINS)}", name="ck_machine_runs_origin"),
        # una ejecución activa por grafo y usuario (409 machine_run_active)
        Index(
            "uq_machine_runs_active",
            "graph_id",
            "created_by",
            unique=True,
            postgresql_where=text(ACTIVE_SQL),
        ),
        # el barrido recorre solo las activas
        Index("ix_machine_runs_active_status", "status", postgresql_where=text(ACTIVE_SQL)),
        Index("ix_machine_runs_graph_created", "graph_id", "created_at"),
        Index("ix_machine_runs_case_id", "case_id"),
        Index("ix_machine_runs_created_by", "created_by"),
        Index("ix_machine_runs_schedule_id", "schedule_id", "created_at"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    graph_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("graphs.id", ondelete="CASCADE"), nullable=False
    )
    case_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("cases.id", ondelete="CASCADE"), nullable=False
    )
    machine_ref: Mapped[str] = mapped_column(String(100), nullable=False)
    definition: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)  # congelada
    definition_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    origin: Mapped[str] = mapped_column(String(8), nullable=False)
    schedule_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("machine_schedules.id", ondelete="SET NULL")
    )
    status: Mapped[str] = mapped_column(
        String(16), default="queued", server_default=text("'queued'"), nullable=False
    )
    step_index: Mapped[int] = _zero()  # siguiente paso de primer nivel
    step_seq: Mapped[int] = _zero()  # contador de avances (idempotencia de advance_machine)
    ws_gen: Mapped[int] = _zero()  # generación del conjunto de trabajo W
    pause_requested: Mapped[bool] = _false()
    confirmed: Mapped[bool] = _false()  # `confirm: true` al lanzar o en la programación
    prompt: Mapped[dict[str, Any] | None] = mapped_column(JSONB)  # prompt_id, texto, plazo…
    resume_at: Mapped[datetime | None] = mapped_column(_TS)
    deadline_at: Mapped[datetime] = mapped_column(_TS, nullable=False)
    # caché de transforms solo posterior a esto (programadas: el inicio de la anterior, F5-19)
    cache_not_before: Mapped[datetime | None] = mapped_column(_TS)
    jobs: Mapped[int] = _zero()  # jobs de transform lanzados (tope max_jobs)
    error: Mapped[dict[str, Any] | None] = mapped_column(JSONB)  # {code, message}
    diff: Mapped[dict[str, Any] | None] = mapped_column(JSONB)  # {new, gone, produced}
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()
    finished_at: Mapped[datetime | None] = mapped_column(_TS)


class MachineRunStep(Base):
    """Un paso ejecutado (o en curso). `seq` es el `step_seq` del avance que lo empezó; `path`,
    su posición en el YAML (`3` o, en una rama de parallel, `2.1`)."""

    __tablename__ = "machine_run_steps"
    run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("machine_runs.id", ondelete="CASCADE"), primary_key=True
    )
    seq: Mapped[int] = mapped_column(Integer, primary_key=True)
    path: Mapped[str] = mapped_column(String(16), primary_key=True)
    index: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    transform_run_ids: Mapped[list[uuid.UUID]] = mapped_column(
        ARRAY(UUID(as_uuid=True)), default=list, server_default=text("'{}'"), nullable=False
    )
    inputs: Mapped[int] = _zero()
    outputs: Mapped[int] = _zero()
    op_seq_from: Mapped[int | None] = mapped_column(BigInteger)
    op_seq_to: Mapped[int | None] = mapped_column(BigInteger)
    note: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = _now()
    finished_at: Mapped[datetime | None] = mapped_column(_TS)


class MachineRunEntity(Base):
    """Alcance S de una ejecución: cada entidad tocada, si la creó (C) y la generación del
    conjunto de trabajo en la que entró (W = las de `ws_gen` igual al de la ejecución)."""

    __tablename__ = "machine_run_entities"
    __table_args__ = (Index("ix_machine_run_entities_ws", "run_id", "ws_gen"),)
    run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("machine_runs.id", ondelete="CASCADE"), primary_key=True
    )
    entity_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    step_seq: Mapped[int] = _zero()
    created: Mapped[bool] = _false()
    ws_gen: Mapped[int] = _zero()


class GraphTrigger(Base):
    """Activación de los triggers de una machine en un grafo (F5-16). Corren como `enabled_by`."""

    __tablename__ = "graph_triggers"
    __table_args__ = (
        Index("ix_graph_triggers_enabled_by", "enabled_by"),
        Index("ix_graph_triggers_enabled", "graph_id", postgresql_where=text("enabled")),
    )
    graph_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("graphs.id", ondelete="CASCADE"), primary_key=True
    )
    machine_ref: Mapped[str] = mapped_column(String(100), primary_key=True)
    enabled: Mapped[bool] = _false()
    enabled_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    confirmed: Mapped[bool] = _false()
    # huella de la definición al activar o confirmar (`fingerprint.of`); NULL en filas anteriores
    definition_sha256: Mapped[str | None] = mapped_column(String(64))
    cursor_seq: Mapped[int] = mapped_column(
        BigInteger, default=0, server_default=text("0"), nullable=False
    )
    disabled_reason: Mapped[str | None] = mapped_column(String(32))
    updated_at: Mapped[datetime] = _now()


class MachineSchedule(Base):
    """Una programación (cron con zona horaria) de una machine sobre unas entradas (F5-18)."""

    __tablename__ = "machine_schedules"
    __table_args__ = (
        Index("ix_machine_schedules_graph_id", "graph_id"),
        Index("ix_machine_schedules_webhook_id", "webhook_id"),
        Index("ix_machine_schedules_created_by", "created_by"),
        Index("ix_machine_schedules_due", "next_run_at", postgresql_where=text("enabled")),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    graph_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("graphs.id", ondelete="CASCADE"), nullable=False
    )
    machine_ref: Mapped[str] = mapped_column(String(100), nullable=False)
    cron: Mapped[str] = mapped_column(String(100), nullable=False)
    tz: Mapped[str] = mapped_column(String(64), nullable=False)
    input_entity_ids: Mapped[list[uuid.UUID]] = mapped_column(
        ARRAY(UUID(as_uuid=True)), nullable=False
    )
    enabled: Mapped[bool] = _true()
    confirmed: Mapped[bool] = _false()
    # huella de la definición al crear o confirmar (`fingerprint.of`); NULL en filas anteriores
    definition_sha256: Mapped[str | None] = mapped_column(String(64))
    webhook_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("notification_webhooks.id", ondelete="SET NULL")
    )
    next_run_at: Mapped[datetime | None] = mapped_column(_TS)
    # sin FK: `machine_runs.schedule_id` ya apunta aquí y un ciclo complica borrar
    last_run_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    retry_until: Mapped[datetime | None] = mapped_column(_TS)
    stopped_reason: Mapped[str | None] = mapped_column(String(32))
    created_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()


class MachineSettings(Base):
    """Interruptores del admin (una sola fila, id = 1; sin fila, todo encendido). Las variables
    de entorno mandan sobre ellos. `updated_by` es el nombre de usuario, sin FK, para que la
    fila no dependa de los usuarios."""

    __tablename__ = "machine_settings"
    __table_args__ = (CheckConstraint("id = 1", name="ck_machine_settings_single"),)
    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    triggers_enabled: Mapped[bool] = _true()
    triggers_per_graph_hour: Mapped[int | None] = mapped_column(Integer)  # None: la variable
    schedules_enabled: Mapped[bool] = _true()
    updated_by: Mapped[str | None] = mapped_column(String(64))
    updated_at: Mapped[datetime] = _now()
