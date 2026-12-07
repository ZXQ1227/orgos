"""Constrain publication approval consumption identity and expiry.

Revision ID: 0047_skill_release_approval_consistency
Revises: 0046_skill_release_governance_guards
"""
import sqlalchemy as sa
from alembic import op

revision = "0047_skill_release_approval_consistency"
down_revision = "0046_skill_release_governance_guards"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_check_constraint(
        "ck_skill_release_approvals_consumption_identity",
        "skill_release_publication_approvals",
        "(consumed_at IS NULL AND consumed_by_issuer IS NULL AND consumed_by_subject_id IS NULL) "
        "OR (consumed_at IS NOT NULL AND consumed_by_issuer IS NOT NULL "
        "AND consumed_by_subject_id IS NOT NULL "
        "AND length(trim(consumed_by_issuer)) > 0 "
        "AND length(trim(consumed_by_subject_id)) > 0)",
    )
    op.create_check_constraint(
        "ck_skill_release_approvals_expiry",
        "skill_release_publication_approvals",
        "expires_at > created_at",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_skill_release_approvals_expiry",
        "skill_release_publication_approvals",
        type_="check",
    )
    op.drop_constraint(
        "ck_skill_release_approvals_consumption_identity",
        "skill_release_publication_approvals",
        type_="check",
    )
