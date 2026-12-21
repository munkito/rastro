"""F7: tokens personales del MCP (`agent_tokens`), solicitudes del agente (`agent_requests`) y
`origin = agent` en `machine_runs` (F7-PLAN §1.1 y §1.4; SYSTEM_DESIGN.md §3).

Revision ID: 0015
Revises: 0014
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY, JSONB

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)
PENDING = sa.text("status = 'pending'")
ORIGINS_OLD = "origin IN ('manual', 'schedule', 'trigger')"
ORIGINS_NEW = "origin IN ('manual', 'schedule', 'trigger', 'agent')"


def _fk(name: str, target: str, ondelete: str, nullable: bool) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(name, sa.UUID(), sa.ForeignKey(target, ondelete=ondelete), nullable=nullable)


def upgrade() -> None:
    op.create_table(
        "agent_tokens",
        sa.Column("id", sa.UUID(), primary_key=True),
        _fk("user_id", "users.id", "CASCADE", False),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("prefix", sa.String(12), nullable=False),
        sa.Column("token_sha256", sa.String(64), nullable=False, unique=True),
        sa.Column("scope", sa.String(16), nullable=False),
        sa.Column("expires_at", TS, nullable=False),
        sa.Column("created_at", TS, server_default=sa.func.now(), nullable=False),
        sa.Column("last_used_at", TS),
        sa.Column("last_used_ip", sa.String(64)),
        sa.Column("revoked_at", TS),
        sa.Column("revoked_reason", sa.String(32)),
        sa.CheckConstraint("scope IN ('read', 'read_write')", name="ck_agent_tokens_scope"),
        sa.CheckConstraint(
            "revoked_reason IS NULL OR revoked_reason IN ('user', 'admin', 'password_change',"
            " 'user_disabled', 'sessions_closed')",
            name="ck_agent_tokens_revoked_reason",
        ),
    )
    op.create_index("ix_agent_tokens_user_created", "agent_tokens", ["user_id", "created_at"])

    op.create_table(
        "agent_requests",
        sa.Column("id", sa.UUID(), primary_key=True),
        _fk("token_id", "agent_tokens.id", "CASCADE", False),
        _fk("user_id", "users.id", "CASCADE", False),
        _fk("graph_id", "graphs.id", "CASCADE", False),
        _fk("case_id", "cases.id", "CASCADE", False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("params", JSONB, nullable=False),
        sa.Column("reasons", ARRAY(sa.String(32)), server_default=sa.text("'{}'"), nullable=False),
        sa.Column("reason_text", sa.String(500)),
        sa.Column("status", sa.String(16), server_default=sa.text("'pending'"), nullable=False),
        sa.Column("auto", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        _fk("decided_by", "users.id", "SET NULL", True),
        sa.Column("decided_at", TS),
        sa.Column("expires_at", TS, nullable=False),
        _fk("run_id", "transform_runs.id", "SET NULL", True),
        _fk("machine_run_id", "machine_runs.id", "SET NULL", True),
        sa.Column("error_code", sa.String(64)),
        sa.Column("created_at", TS, server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("kind IN ('transform', 'machine')", name="ck_agent_requests_kind"),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'rejected', 'expired', 'failed', 'cancelled')",
            name="ck_agent_requests_status",
        ),
    )
    for col in ("token_id", "graph_id", "case_id", "decided_by", "run_id", "machine_run_id"):
        op.create_index(f"ix_agent_requests_{col}", "agent_requests", [col])
    op.create_index("ix_agent_requests_user_created", "agent_requests", ["user_id", "created_at"])
    for name, col in (("token", "token_id"), ("user", "user_id"), ("expires", "expires_at")):
        op.create_index(
            f"ix_agent_requests_pending_{name}", "agent_requests", [col], postgresql_where=PENDING
        )

    op.drop_constraint("ck_machine_runs_origin", "machine_runs", type_="check")
    op.create_check_constraint("ck_machine_runs_origin", "machine_runs", ORIGINS_NEW)


def downgrade() -> None:
    # las ejecuciones lanzadas por el agente pasan a `manual` para que quepan en el CHECK antiguo
    op.execute("UPDATE machine_runs SET origin = 'manual' WHERE origin = 'agent'")
    op.drop_constraint("ck_machine_runs_origin", "machine_runs", type_="check")
    op.create_check_constraint("ck_machine_runs_origin", "machine_runs", ORIGINS_OLD)
    op.drop_table("agent_requests")
    op.drop_table("agent_tokens")
