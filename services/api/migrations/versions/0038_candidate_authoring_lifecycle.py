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
    op.create_check_constraint(
        "ck_skill_candidates_successor_not_self",
        "skill_candidates",
        "superseded_by_candidate_id IS NULL OR superseded_by_candidate_id <> id",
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
    op.create_unique_constraint(
        "uq_skill_candidates_id_org_owner",
        "skill_candidates",
        ["id", "organization_id", "owner_issuer", "owner_subject_id"],
    )
    op.create_table(
        "skill_candidate_review_grants",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("candidate_id", sa.Uuid(), nullable=False),
        sa.Column("owner_issuer", sa.String(120), nullable=False),
        sa.Column("owner_subject_id", sa.String(200), nullable=False),
        sa.Column("reviewer_issuer", sa.String(120), nullable=False),
        sa.Column("reviewer_subject_id", sa.String(200), nullable=False),
        sa.Column("status", sa.String(16), server_default="active", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_by_issuer", sa.String(120), nullable=True),
        sa.Column("revoked_by_subject_id", sa.String(200), nullable=True),
        sa.CheckConstraint(
            "length(trim(owner_issuer)) > 0 AND length(trim(owner_subject_id)) > 0 "
            "AND length(trim(reviewer_issuer)) > 0 AND length(trim(reviewer_subject_id)) > 0 "
            "AND (owner_issuer <> reviewer_issuer OR owner_subject_id <> reviewer_subject_id)",
            name="ck_skill_candidate_review_grants_distinct_humans",
        ),
        sa.CheckConstraint(
            "(status = 'active' AND revoked_at IS NULL AND revoked_by_issuer IS NULL "
            "AND revoked_by_subject_id IS NULL) OR "
            "(status = 'revoked' AND revoked_at IS NOT NULL "
            "AND revoked_by_issuer IS NOT NULL AND revoked_by_subject_id IS NOT NULL)",
            name="ck_skill_candidate_review_grants_revocation",
        ),
        sa.ForeignKeyConstraint(
            ["candidate_id", "organization_id", "owner_issuer", "owner_subject_id"],
            [
                "skill_candidates.id", "skill_candidates.organization_id",
                "skill_candidates.owner_issuer", "skill_candidates.owner_subject_id",
            ],
            ondelete="CASCADE",
            name="fk_skill_candidate_review_grants_candidate_owner",
        ),
        sa.PrimaryKeyConstraint("id"),

    )
    op.create_index(
        "uq_skill_candidate_review_grants_active_reviewer",
        "skill_candidate_review_grants",
        ["organization_id", "candidate_id", "reviewer_issuer", "reviewer_subject_id"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )
    op.create_index(
        "ix_skill_candidate_review_grants_active",
        "skill_candidate_review_grants",
        ["organization_id", "candidate_id", "status"],
    )

    op.create_index(
        "uq_skill_candidate_decisions_command_idempotency",
        "skill_candidate_decisions",
        ["organization_id", "candidate_id", "command_idempotency_key"],
        unique=True,
        postgresql_where=sa.text("command_idempotency_key IS NOT NULL"),
    )


def downgrade() -> None:
    bind = op.get_bind()
    has_new_lifecycle_data = bind.execute(
        sa.text(
            """
            SELECT EXISTS (
                SELECT 1 FROM skill_candidates
                WHERE status = 'withdrawn' OR superseded_by_candidate_id IS NOT NULL
                UNION ALL
                SELECT 1 FROM skill_candidate_decisions
                WHERE decision_type IN ('revised', 'withdrawn')
                   OR command_idempotency_key IS NOT NULL
                UNION ALL
                SELECT 1 FROM skill_candidate_review_grants
            )
            """
        )
    ).scalar_one()
    if has_new_lifecycle_data:
        raise RuntimeError(
            "Cannot downgrade Candidate authoring lifecycle while withdrawal, "
            "revision, command receipt, successor or review-grant history exists."
        )

    op.drop_index(
        "uq_skill_candidate_review_grants_active_reviewer",
        table_name="skill_candidate_review_grants",
    )
    op.drop_index(
        "ix_skill_candidate_review_grants_active",
        table_name="skill_candidate_review_grants",
    )
    op.drop_table("skill_candidate_review_grants")
    op.drop_constraint(
        "uq_skill_candidates_id_org_owner",
        "skill_candidates",
        type_="unique",
    )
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
        "ck_skill_candidates_successor_not_self",
        "skill_candidates",
        type_="check",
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
