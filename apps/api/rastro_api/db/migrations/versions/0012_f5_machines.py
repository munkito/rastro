"""F5: machines propias, ejecuciones, triggers, programaciones, avisos y webhooks

Todas las tablas de F5 (SYSTEM_DESIGN §3) y el origen de `transform_runs`. E4, E5 y E6 no tocan
esta migración (F5-PLAN §2.4).

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-21 10:00:00
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None

ACTIVE = "status IN ('queued', 'running', 'paused', 'waiting_user', 'waiting_capacity')"
STATUSES = (
    "status IN ('queued', 'running', 'paused', 'waiting_user', 'waiting_capacity', 'done',"
    " 'error', 'cancelled')"
)
TS = sa.DateTime(timezone=True)
JSONB = postgresql.JSONB(astext_type=sa.Text())


def _now(name: str) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(name, TS, server_default=sa.text("now()"), nullable=False)


def _flag(name: str, default: bool) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        name, sa.Boolean(), server_default=sa.text("true" if default else "false"), nullable=False
    )


def _int0(name: str, kind: type = sa.Integer) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(name, kind(), server_default=sa.text("0"), nullable=False)


def _users_fk(name: str, ondelete: str | None, nullable: bool) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        name, sa.UUID(), sa.ForeignKey("users.id", ondelete=ondelete), nullable=nullable
    )


def upgrade() -> None:
    op.create_table(
        "machine_settings",
        sa.Column("id", sa.SmallInteger(), primary_key=True),
        _flag("triggers_enabled", True),
        sa.Column("triggers_per_graph_hour", sa.Integer()),
        _flag("schedules_enabled", True),
        sa.Column("updated_by", sa.String(64)),
        _now("updated_at"),
        sa.CheckConstraint("id = 1", name="ck_machine_settings_single"),
    )
    op.execute("INSERT INTO machine_settings (id) VALUES (1)")
    op.create_table(
        "machines",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("yaml", sa.Text(), nullable=False),
        sa.Column("definition", JSONB, nullable=False),
        sa.Column("contract", sa.SmallInteger(), server_default=sa.text("1"), nullable=False),
        sa.Column("version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        _users_fk("created_by", "CASCADE", False),
        _now("created_at"),
        _now("updated_at"),
        sa.CheckConstraint("octet_length(yaml) <= 65536", name="ck_machines_yaml_size"),
    )
    op.create_index("ix_machines_created_by", "machines", ["created_by"])
    op.create_table(
        "notification_webhooks",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("name", sa.String(64), nullable=False, unique=True),
        sa.Column("url", sa.String(2048), nullable=False),
        sa.Column("secret_enc", sa.Text(), nullable=False),
        _flag("enabled", True),
        sa.Column("last_status", sa.Integer()),
        sa.Column("last_error", sa.Text()),
        sa.Column("last_at", TS),
        _users_fk("created_by", "SET NULL", True),
        _now("created_at"),
    )
    op.create_index("ix_notification_webhooks_created_by", "notification_webhooks", ["created_by"])
    op.create_table(
        "notifications",
        sa.Column("id", sa.UUID(), primary_key=True),
        _users_fk("user_id", "CASCADE", False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("payload", JSONB, nullable=False),
        _now("created_at"),
        sa.Column("read_at", TS),
    )
    op.create_index(
        "ix_notifications_unread",
        "notifications",
        ["user_id"],
        postgresql_where=sa.text("read_at IS NULL"),
    )
    op.create_index("ix_notifications_user_created", "notifications", ["user_id", "created_at"])
    op.create_table(
        "graph_triggers",
        sa.Column(
            "graph_id",
            sa.UUID(),
            sa.ForeignKey("graphs.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("machine_ref", sa.String(100), primary_key=True),
        _flag("enabled", False),
        _users_fk("enabled_by", "SET NULL", True),
        _flag("confirmed", False),
        _int0("cursor_seq", sa.BigInteger),
        sa.Column("disabled_reason", sa.String(32)),
        _now("updated_at"),
    )
    op.create_index(
        "ix_graph_triggers_enabled",
        "graph_triggers",
        ["graph_id"],
        postgresql_where=sa.text("enabled"),
    )
    op.create_index("ix_graph_triggers_enabled_by", "graph_triggers", ["enabled_by"])
    op.create_table(
        "machine_schedules",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column(
            "graph_id", sa.UUID(), sa.ForeignKey("graphs.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("machine_ref", sa.String(100), nullable=False),
        sa.Column("cron", sa.String(64), nullable=False),
        sa.Column("tz", sa.String(64), nullable=False),
        sa.Column("input_entity_ids", postgresql.ARRAY(sa.UUID()), nullable=False),
        _flag("enabled", True),
        _flag("confirmed", False),
        sa.Column(
            "webhook_id",
            sa.UUID(),
            sa.ForeignKey("notification_webhooks.id", ondelete="SET NULL"),
        ),
        sa.Column("next_run_at", TS),
        sa.Column("last_run_id", sa.UUID()),
        sa.Column("retry_until", TS),
        sa.Column("stopped_reason", sa.String(32)),
        _users_fk("created_by", "CASCADE", False),
        _now("created_at"),
        _now("updated_at"),
    )
    op.create_index("ix_machine_schedules_created_by", "machine_schedules", ["created_by"])
    op.create_index(
        "ix_machine_schedules_due",
        "machine_schedules",
        ["next_run_at"],
        postgresql_where=sa.text("enabled"),
    )
    op.create_index("ix_machine_schedules_graph_id", "machine_schedules", ["graph_id"])
    op.create_index("ix_machine_schedules_webhook_id", "machine_schedules", ["webhook_id"])
    op.create_table(
        "machine_runs",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column(
            "graph_id", sa.UUID(), sa.ForeignKey("graphs.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "case_id", sa.UUID(), sa.ForeignKey("cases.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("machine_ref", sa.String(100), nullable=False),
        sa.Column("definition", JSONB, nullable=False),
        sa.Column("definition_sha256", sa.String(64), nullable=False),
        sa.Column("origin", sa.String(8), nullable=False),
        sa.Column(
            "schedule_id",
            sa.UUID(),
            sa.ForeignKey("machine_schedules.id", ondelete="SET NULL"),
        ),
        sa.Column("status", sa.String(16), server_default=sa.text("'queued'"), nullable=False),
        _int0("step_index"),
        _int0("step_seq"),
        _int0("ws_gen"),
        _flag("pause_requested", False),
        _flag("confirmed", False),
        sa.Column("prompt", JSONB),
        sa.Column("resume_at", TS),
        sa.Column("deadline_at", TS, nullable=False),
        sa.Column("cache_not_before", TS),
        _int0("jobs"),
        sa.Column("error", JSONB),
        sa.Column("diff", JSONB),
        _users_fk("created_by", None, False),
        _now("created_at"),
        _now("updated_at"),
        sa.Column("finished_at", TS),
        sa.CheckConstraint(
            "origin IN ('manual', 'schedule', 'trigger')", name="ck_machine_runs_origin"
        ),
        sa.CheckConstraint(STATUSES, name="ck_machine_runs_status"),
    )
    op.create_index(
        "ix_machine_runs_active_status",
        "machine_runs",
        ["status"],
        postgresql_where=sa.text(ACTIVE),
    )
    op.create_index("ix_machine_runs_case_id", "machine_runs", ["case_id"])
    op.create_index("ix_machine_runs_created_by", "machine_runs", ["created_by"])
    op.create_index("ix_machine_runs_graph_created", "machine_runs", ["graph_id", "created_at"])
    op.create_index("ix_machine_runs_schedule_id", "machine_runs", ["schedule_id", "created_at"])
    op.create_index(
        "uq_machine_runs_active",
        "machine_runs",
        ["graph_id", "created_by"],
        unique=True,
        postgresql_where=sa.text(ACTIVE),
    )
    op.create_table(
        "machine_run_entities",
        sa.Column(
            "run_id",
            sa.UUID(),
            sa.ForeignKey("machine_runs.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("entity_id", sa.UUID(), primary_key=True),
        _int0("step_seq"),
        _flag("created", False),
        _int0("ws_gen"),
    )
    op.create_index("ix_machine_run_entities_ws", "machine_run_entities", ["run_id", "ws_gen"])
    op.create_table(
        "machine_run_steps",
        sa.Column(
            "run_id",
            sa.UUID(),
            sa.ForeignKey("machine_runs.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("seq", sa.Integer(), primary_key=True),
        sa.Column("path", sa.String(16), primary_key=True),
        sa.Column("index", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column(
            "transform_run_ids",
            postgresql.ARRAY(sa.UUID()),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        _int0("inputs"),
        _int0("outputs"),
        sa.Column("op_seq_from", sa.BigInteger()),
        sa.Column("op_seq_to", sa.BigInteger()),
        sa.Column("note", sa.Text()),
        _now("started_at"),
        sa.Column("finished_at", TS),
    )
    op.add_column("transform_runs", sa.Column("machine_run_id", sa.UUID()))
    op.add_column("transform_runs", sa.Column("machine_step", sa.Integer()))
    op.add_column("transform_runs", _int0("trigger_depth", sa.SmallInteger))
    op.add_column("transform_runs", sa.Column("trigger_ref", sa.String(100)))
    op.create_index("ix_transform_runs_machine_run_id", "transform_runs", ["machine_run_id"])
    op.create_foreign_key(
        "transform_runs_machine_run_id_fkey",
        "transform_runs",
        "machine_runs",
        ["machine_run_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint("transform_runs_machine_run_id_fkey", "transform_runs", type_="foreignkey")
    op.drop_index("ix_transform_runs_machine_run_id", table_name="transform_runs")
    for column in ("trigger_ref", "trigger_depth", "machine_step", "machine_run_id"):
        op.drop_column("transform_runs", column)
    # los índices caen con su tabla
    for table in (
        "machine_run_steps",
        "machine_run_entities",
        "machine_runs",
        "machine_schedules",
        "graph_triggers",
        "notifications",
        "notification_webhooks",
        "machines",
        "machine_settings",
    ):
        op.drop_table(table)
