"""Add organization-scoped Skill Candidate eligibility policy registry.

Revision ID: 0033_candidate_policy_registry
Revises: 0032_candidate_rev_integrity
"""

import sqlalchemy as sa
from alembic import op

revision = "0033_candidate_policy_registry"
down_revision = "0032_candidate_rev_integrity"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "skill_candidate_policies",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.String(80), nullable=False),
        sa.Column("status", sa.String(16), server_default="draft", nullable=False),
        sa.Column("revision", sa.Integer(), server_default="1", nullable=False),
        sa.Column("min_occurrences", sa.Integer(), nullable=False),
        sa.Column("min_score", sa.Integer(), nullable=False),
        sa.Column("allowed_scoring_policy_versions", sa.JSON(), nullable=False),
        sa.Column("created_by_issuer", sa.String(120), nullable=False),
        sa.Column("created_by_subject_id", sa.String(200), nullable=False),
        sa.Column("created_by_actor_type", sa.String(24), nullable=False),
        sa.Column("approved_by_issuer", sa.String(120), nullable=True),
        sa.Column("approved_by_subject_id", sa.String(200), nullable=True),
        sa.Column("approved_by_actor_type", sa.String(24), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'approved', 'disabled')",
            name="ck_skill_candidate_policies_status",
        ),
        sa.CheckConstraint(
            "revision > 0 AND min_occurrences BETWEEN 1 AND 500 "
            "AND min_score BETWEEN 0 AND 100",
            name="ck_skill_candidate_policies_bounds",
        ),
        sa.CheckConstraint(
            "length(trim(version)) > 0 AND length(trim(created_by_issuer)) > 0 "
            "AND length(trim(created_by_subject_id)) > 0 "
            "AND created_by_actor_type = 'human'",
            name="ck_skill_candidate_policies_creator",
        ),
        sa.CheckConstraint(
            "json_typeof(allowed_scoring_policy_versions) = 'array' "
            "AND json_array_length(allowed_scoring_policy_versions) BETWEEN 1 AND 20",
            name="ck_skill_candidate_policies_scoring_versions",
        ),
        sa.CheckConstraint(
            "(status = 'draft' AND approved_by_issuer IS NULL "
            "AND approved_by_subject_id IS NULL AND approved_by_actor_type IS NULL) "
            "OR (status IN ('approved', 'disabled') "
            "AND approved_by_issuer IS NOT NULL "
            "AND approved_by_subject_id IS NOT NULL "
            "AND length(trim(approved_by_issuer)) > 0 "
            "AND length(trim(approved_by_subject_id)) > 0 "
            "AND approved_by_actor_type = 'human')",
            name="ck_skill_candidate_policies_approval_identity",
        ),
        sa.CheckConstraint(
            "approved_by_issuer IS NULL OR "
            "(approved_by_subject_id IS NOT NULL AND "
            "(approved_by_issuer <> created_by_issuer OR "
            "approved_by_subject_id <> created_by_subject_id))",
            name="ck_skill_candidate_policies_separate_approver",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            ondelete="CASCADE",
            name="fk_skill_candidate_policies_organization",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_skill_candidate_policies"),
        sa.UniqueConstraint(
            "organization_id", "version",
            name="uq_skill_candidate_policies_org_version",
        ),
        sa.UniqueConstraint(
            "id", "organization_id", "version",
            name="uq_skill_candidate_policies_id_org_version",
        ),
    )
    op.create_index(
        "ix_skill_candidate_policies_org_status",
        "skill_candidate_policies",
        ["organization_id", "status", "created_at"],
    )

    op.create_table(
        "skill_candidate_policy_decisions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("policy_id", sa.Uuid(), nullable=False),
        sa.Column("policy_version", sa.String(80), nullable=False),
        sa.Column("policy_revision", sa.Integer(), nullable=False),
        sa.Column("decision_type", sa.String(16), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("actor_issuer", sa.String(120), nullable=False),
        sa.Column("actor_subject_id", sa.String(200), nullable=False),
        sa.Column("actor_type", sa.String(24), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "decision_type IN ('approved', 'disabled')",
            name="ck_skill_candidate_policy_decisions_type",
        ),
        sa.CheckConstraint(
            "policy_revision > 1 AND length(trim(actor_issuer)) > 0 "
            "AND length(trim(actor_subject_id)) > 0 AND actor_type = 'human'",
            name="ck_skill_candidate_policy_decisions_actor",
        ),
        sa.CheckConstraint(
            "decision_type != 'disabled' OR length(trim(coalesce(reason, ''))) > 0",
            name="ck_skill_candidate_policy_decisions_disable_reason",
        ),
        sa.ForeignKeyConstraint(
            ["policy_id", "organization_id", "policy_version"],
            [
                "skill_candidate_policies.id",
                "skill_candidate_policies.organization_id",
                "skill_candidate_policies.version",
            ],
            ondelete="CASCADE",
            name="fk_skill_candidate_policy_decisions_policy",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_skill_candidate_policy_decisions"),
        sa.UniqueConstraint(
            "policy_id", "policy_revision",
            name="uq_skill_candidate_policy_decisions_revision",
        ),
    )
    op.create_index(
        "ix_skill_candidate_policy_decisions_history",
        "skill_candidate_policy_decisions",
        ["organization_id", "policy_id", "created_at"],
    )

    op.execute(
        """
        CREATE FUNCTION guard_skill_candidate_policy_update()
        RETURNS trigger AS $$
        BEGIN
            IF NEW.organization_id IS DISTINCT FROM OLD.organization_id
               OR NEW.version IS DISTINCT FROM OLD.version
               OR NEW.min_occurrences IS DISTINCT FROM OLD.min_occurrences
               OR NEW.min_score IS DISTINCT FROM OLD.min_score
               OR NEW.allowed_scoring_policy_versions::text IS DISTINCT FROM
                  OLD.allowed_scoring_policy_versions::text
               OR NEW.created_by_issuer IS DISTINCT FROM OLD.created_by_issuer
               OR NEW.created_by_subject_id IS DISTINCT FROM OLD.created_by_subject_id
               OR NEW.created_by_actor_type IS DISTINCT FROM OLD.created_by_actor_type
               OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
                RAISE EXCEPTION 'Skill Candidate policy definition is immutable';
            END IF;

            IF NEW.revision <> OLD.revision + 1 THEN
                RAISE EXCEPTION 'Skill Candidate policy revision must increment by one';
            END IF;

            IF OLD.status = 'draft' AND NEW.status = 'approved' THEN
                IF NEW.approved_by_issuer IS NULL
                   OR NEW.approved_by_subject_id IS NULL
                   OR NEW.approved_by_actor_type <> 'human'
                   OR (NEW.approved_by_issuer = OLD.created_by_issuer
                       AND NEW.approved_by_subject_id = OLD.created_by_subject_id) THEN
                    RAISE EXCEPTION 'Policy approval requires a distinct human approver';
                END IF;
            ELSIF OLD.status = 'approved' AND NEW.status = 'disabled' THEN
                IF NEW.approved_by_issuer IS DISTINCT FROM OLD.approved_by_issuer
                   OR NEW.approved_by_subject_id IS DISTINCT FROM OLD.approved_by_subject_id
                   OR NEW.approved_by_actor_type IS DISTINCT FROM OLD.approved_by_actor_type THEN
                    RAISE EXCEPTION 'Policy disable cannot rewrite approval identity';
                END IF;
            ELSE
                RAISE EXCEPTION 'Invalid Skill Candidate policy transition';
            END IF;

            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_skill_candidate_policy_update_guard
        BEFORE UPDATE ON skill_candidate_policies
        FOR EACH ROW EXECUTE FUNCTION guard_skill_candidate_policy_update()
        """
    )
    op.execute(
        """
        CREATE FUNCTION reject_skill_candidate_policy_decision_update()
        RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'Skill Candidate policy decisions are immutable';
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_skill_candidate_policy_decision_immutable
        BEFORE UPDATE ON skill_candidate_policy_decisions
        FOR EACH ROW EXECUTE FUNCTION reject_skill_candidate_policy_decision_update()
        """
    )


def downgrade() -> None:
    op.execute(
        "DROP TRIGGER IF EXISTS trg_skill_candidate_policy_decision_immutable "
        "ON skill_candidate_policy_decisions"
    )
    op.execute("DROP FUNCTION IF EXISTS reject_skill_candidate_policy_decision_update()")
    op.execute(
        "DROP TRIGGER IF EXISTS trg_skill_candidate_policy_update_guard "
        "ON skill_candidate_policies"
    )
    op.execute("DROP FUNCTION IF EXISTS guard_skill_candidate_policy_update()")
    op.drop_index(
        "ix_skill_candidate_policy_decisions_history",
        table_name="skill_candidate_policy_decisions",
    )
    op.drop_table("skill_candidate_policy_decisions")
    op.drop_index(
        "ix_skill_candidate_policies_org_status",
        table_name="skill_candidate_policies",
    )
    op.drop_table("skill_candidate_policies")
