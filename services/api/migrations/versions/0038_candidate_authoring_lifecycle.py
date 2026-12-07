"""Add explicit Skill Candidate authoring, withdrawal and command idempotency.

Revision ID: 0038_candidate_authoring_lifecycle
Revises: 0037_memory_deletion
"""
import sqlalchemy as sa
from alembic import op

revision = "0038_candidate_authoring_lifecycle"
down_revision = "0037_memory_deletion"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("ck_skill_candidates_status", "skill_candidates", type_="check")
    op.create_check_constraint(
        "ck_skill_candidates_status",
        "skill_candidates",
        "status IN ('draft', 'in_review', 'approved_for_evaluation', "
        "'rejected', 'superseded', 'withdrawn')",
    )
    op.add_column(
        "skill_candidates",
        sa.Column("superseded_by_candidate_id", sa.Uuid(), nullable=True),
    )
    op.create_foreign_key(
        "fk_skill_candidates_successor_same_org",
        "skill_candidates",
        "skill_candidates",
        ["superseded_by_candidate_id", "organization_id"],
        ["id", "organization_id"],
        ondelete="RESTRICT",
    )

    op.drop_constraint(
        "ck_skill_candidate_decisions_type",
        "skill_candidate_decisions",
        type_="check",
    )
    op.create_check_constraint(
        "ck_skill_candidate_decisions_type",
        "skill_candidate_decisions",
        "decision_type IN ('submitted', 'revised', 'approved_for_evaluation', "
        "'rejected', 'superseded', 'withdrawn')",
    )
    op.add_column(
        "skill_candidate_decisions",
        sa.Column("command_idempotency_key", sa.String(160), nullable=True),
    )
    op.add_column(
        "skill_candidate_decisions",
        sa.Column("command_request_hash", sa.String(64), nullable=True),
    )
    op.create_check_constraint(
        "ck_skill_candidate_decisions_idempotency",
        "skill_candidate_decisions",
        "(command_idempotency_key IS NULL AND command_request_hash IS NULL) OR "
        "(length(trim(command_idempotency_key)) BETWEEN 8 AND 160 AND "
        "command_idempotency_key = btrim(command_idempotency_key) AND "
        "command_request_hash ~ '^[0-9a-f]{64}$')",
    )
    op.create_index(
        "uq_skill_candidate_decisions_command_idempotency",
        "skill_candidate_decisions",
        ["organization_id", "candidate_id", "command_idempotency_key"],
        unique=True,
        postgresql_where=sa.text("command_idempotency_key IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_skill_candidate_decisions_command_idempotency",
        table_name="skill_candidate_decisions",
    )
    op.drop_constraint(
        "ck_skill_candidate_decisions_idempotency",
        "skill_candidate_decisions",
        type_="check",
    )
    op.drop_column("skill_candidate_decisions", "command_request_hash")
    op.drop_column("skill_candidate_decisions", "command_idempotency_key")
    op.drop_constraint(
        "ck_skill_candidate_decisions_type",
        "skill_candidate_decisions",
        type_="check",
    )
    op.create_check_constraint(
        "ck_skill_candidate_decisions_type",
        "skill_candidate_decisions",
        "decision_type IN ('submitted', 'approved_for_evaluation', 'rejected', 'superseded')",
    )
    op.drop_constraint(
        "fk_skill_candidates_successor_same_org",
        "skill_candidates",
        type_="foreignkey",
    )
    op.drop_column("skill_candidates", "superseded_by_candidate_id")
    op.drop_constraint("ck_skill_candidates_status", "skill_candidates", type_="check")
    op.create_check_constraint(
        "ck_skill_candidates_status",
        "skill_candidates",
        "status IN ('draft', 'in_review', 'approved_for_evaluation', 'rejected', 'superseded')",
    )
