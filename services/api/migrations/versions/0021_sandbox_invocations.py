"""Persist signed Sandbox invocation bindings.

Revision ID: 0021_sandbox_invocations
Revises: 0020_identity_subject_locks
"""
import sqlalchemy as sa
from alembic import op

revision = "0021_sandbox_invocations"
down_revision = "0020_identity_subject_locks"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "sandbox_invocations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("invocation_id", sa.String(length=36), nullable=False),
        sa.Column("nonce_hash", sa.String(length=64), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("agent_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("tool_call_id", sa.Uuid(), nullable=False),
        sa.Column("tool_code", sa.String(length=100), nullable=False),
        sa.Column("tool_version", sa.String(length=40), nullable=False),
        sa.Column("input_hash", sa.String(length=64), nullable=False),
        sa.Column("revocation_generation", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="issued"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("output_hash", sa.String(length=64), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["agent_id"], ["agent_instances.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["run_id"], ["agent_runs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tool_call_id"], ["agent_tool_calls.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("invocation_id"),
        sa.UniqueConstraint("nonce_hash"),
    )
    op.create_index(
        "ix_sandbox_invocations_org_created",
        "sandbox_invocations",
        ["organization_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_sandbox_invocations_org_created", table_name="sandbox_invocations")
    op.drop_table("sandbox_invocations")
