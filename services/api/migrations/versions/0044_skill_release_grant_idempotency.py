"""Add idempotency key to Skill Release governance grants.

Revision ID: 0044_skill_release_grant_idempotency
Revises: 0043_skill_release_reference_closure
"""
import sqlalchemy as sa
from alembic import op

revision = "0044_skill_release_grant_idempotency"
down_revision = "0043_skill_release_reference_closure"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "skill_release_governance_grants",
        sa.Column("idempotency_key", sa.String(160), nullable=True),
    )
    op.execute(
        "UPDATE skill_release_governance_grants "
        "SET idempotency_key = 'legacy-' || id::text"
    )
    op.alter_column(
        "skill_release_governance_grants",
        "idempotency_key",
        nullable=False,
    )
    op.create_unique_constraint(
        "uq_skill_release_governance_grants_idempotency",
        "skill_release_governance_grants",
        ["organization_id", "idempotency_key"],
    )
    op.create_check_constraint(
        "ck_skill_release_governance_grants_idempotency",
        "skill_release_governance_grants",
        "length(idempotency_key) BETWEEN 8 AND 160",
    )


def downgrade() -> None:
    bind = op.get_bind()
    has_grants = bind.execute(
        sa.text("SELECT EXISTS (SELECT 1 FROM skill_release_governance_grants)")
    ).scalar_one()
    if has_grants:
        raise RuntimeError(
            "Cannot downgrade grant idempotency while governance grants exist."
        )
    op.drop_constraint(
        "ck_skill_release_governance_grants_idempotency",
        "skill_release_governance_grants",
        type_="check",
    )
    op.drop_constraint(
        "uq_skill_release_governance_grants_idempotency",
        "skill_release_governance_grants",
        type_="unique",
    )
    op.drop_column("skill_release_governance_grants", "idempotency_key")
