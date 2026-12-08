"""Add one-way invalidation to pending Skill Release approvals.

Revision ID: 0048_skill_release_approval_invalidation
Revises: 0047_skill_release_approval_consistency
"""
import sqlalchemy as sa
from alembic import op

revision = "0048_skill_release_approval_invalidation"
down_revision = "0047_skill_release_approval_consistency"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "skill_release_publication_approvals",
        sa.Column("invalidated_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "skill_release_publication_approvals",
        sa.Column("invalidated_by_issuer", sa.String(120), nullable=True),
    )
    op.add_column(
        "skill_release_publication_approvals",
        sa.Column("invalidated_by_subject_id", sa.String(200), nullable=True),
    )
    op.add_column(
        "skill_release_publication_approvals",
        sa.Column("invalidation_reason", sa.Text(), nullable=True),
    )
    op.create_check_constraint(
        "ck_skill_release_approvals_consumption_or_invalidation",
        "skill_release_publication_approvals",
        """
        (
            consumed_at IS NULL
            AND consumed_by_issuer IS NULL
            AND consumed_by_subject_id IS NULL
            AND invalidated_at IS NULL
            AND invalidated_by_issuer IS NULL
            AND invalidated_by_subject_id IS NULL
            AND invalidation_reason IS NULL
        )
        OR (
            consumed_at IS NOT NULL
            AND consumed_by_issuer IS NOT NULL
            AND consumed_by_subject_id IS NOT NULL
            AND invalidated_at IS NULL
            AND invalidated_by_issuer IS NULL
            AND invalidated_by_subject_id IS NULL
            AND invalidation_reason IS NULL
        )
        OR (
            consumed_at IS NULL
            AND consumed_by_issuer IS NULL
            AND consumed_by_subject_id IS NULL
            AND invalidated_at IS NOT NULL
            AND invalidated_by_issuer IS NOT NULL
            AND invalidated_by_subject_id IS NOT NULL
            AND length(trim(invalidated_by_issuer)) > 0
            AND length(trim(invalidated_by_subject_id)) > 0
            AND invalidation_reason IS NOT NULL
            AND length(trim(invalidation_reason)) > 0
        )
        """,
    )
    op.execute("""
        CREATE OR REPLACE FUNCTION prevent_skill_release_approval_mutation()
        RETURNS trigger AS $skill_release_approval$
        BEGIN
            IF TG_OP = 'UPDATE'
                AND ROW(
                    OLD.id, OLD.organization_id, OLD.release_id, OLD.release_hash, OLD.action,
                    OLD.channel, OLD.expected_channel_version, OLD.target_release_id, OLD.reason,
                    OLD.approver_issuer, OLD.approver_subject_id, OLD.created_at, OLD.expires_at,
                    OLD.idempotency_key, OLD.request_hash
                ) IS NOT DISTINCT FROM ROW(
                    NEW.id, NEW.organization_id, NEW.release_id, NEW.release_hash, NEW.action,
                    NEW.channel, NEW.expected_channel_version, NEW.target_release_id, NEW.reason,
                    NEW.approver_issuer, NEW.approver_subject_id, NEW.created_at, NEW.expires_at,
                    NEW.idempotency_key, NEW.request_hash
                )
                AND OLD.consumed_at IS NULL
                AND OLD.invalidated_at IS NULL
                AND (
                    (
                        NEW.consumed_at IS NOT NULL
                        AND NEW.consumed_by_issuer IS NOT NULL
                        AND NEW.consumed_by_subject_id IS NOT NULL
                        AND NEW.invalidated_at IS NULL
                        AND NEW.invalidated_by_issuer IS NULL
                        AND NEW.invalidated_by_subject_id IS NULL
                        AND NEW.invalidation_reason IS NULL
                    )
                    OR (
                        NEW.consumed_at IS NULL
                        AND NEW.consumed_by_issuer IS NULL
                        AND NEW.consumed_by_subject_id IS NULL
                        AND NEW.invalidated_at IS NOT NULL
                        AND NEW.invalidated_by_issuer IS NOT NULL
                        AND NEW.invalidated_by_subject_id IS NOT NULL
                        AND NEW.invalidation_reason IS NOT NULL
                        AND length(trim(NEW.invalidation_reason)) > 0
                    )
                )
            THEN RETURN NEW; END IF;
            RAISE EXCEPTION 'Skill Release approvals are immutable except one-time consumption '
                'or invalidation';
        END;
        $skill_release_approval$ LANGUAGE plpgsql
    """)


def downgrade() -> None:
    bind = op.get_bind()
    has_invalidated = bind.execute(
        sa.text(
            "SELECT EXISTS (SELECT 1 FROM skill_release_publication_approvals "
            "WHERE invalidated_at IS NOT NULL)"
        )
    ).scalar_one()
    if has_invalidated:
        raise RuntimeError(
            "Cannot downgrade approval invalidation while invalidated approvals exist."
        )
    op.drop_constraint(
        "ck_skill_release_approvals_consumption_or_invalidation",
        "skill_release_publication_approvals",
        type_="check",
    )
    op.execute("""
        CREATE OR REPLACE FUNCTION prevent_skill_release_approval_mutation()
        RETURNS trigger AS $skill_release_approval$
        BEGIN
            IF TG_OP = 'UPDATE'
                AND OLD.consumed_at IS NULL
                AND NEW.consumed_at IS NOT NULL
                AND ROW(OLD.id, OLD.organization_id, OLD.release_id, OLD.release_hash, OLD.action,
                        OLD.channel, OLD.expected_channel_version, OLD.target_release_id, OLD.reason,
                        OLD.approver_issuer, OLD.approver_subject_id, OLD.created_at, OLD.expires_at,
                        OLD.idempotency_key, OLD.request_hash)
                    IS NOT DISTINCT FROM
                    ROW(NEW.id, NEW.organization_id, NEW.release_id, NEW.release_hash, NEW.action,
                        NEW.channel, NEW.expected_channel_version, NEW.target_release_id, NEW.reason,
                        NEW.approver_issuer, NEW.approver_subject_id, NEW.created_at, NEW.expires_at,
                        NEW.idempotency_key, NEW.request_hash)
            THEN RETURN NEW; END IF;
            RAISE EXCEPTION 'Skill Release approvals are immutable except single-use consumption';
        END;
        $skill_release_approval$ LANGUAGE plpgsql
    """)
    op.drop_column("skill_release_publication_approvals", "invalidation_reason")
    op.drop_column("skill_release_publication_approvals", "invalidated_by_subject_id")
    op.drop_column("skill_release_publication_approvals", "invalidated_by_issuer")
    op.drop_column("skill_release_publication_approvals", "invalidated_at")
