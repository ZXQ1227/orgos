"""Persist canonical request hash for publication approval idempotency.

Revision ID: 0045_skill_release_approval_request_hash
Revises: 0044_skill_release_grant_idempotency
"""
import hashlib
import sqlalchemy as sa
from alembic import op

revision = "0045_skill_release_approval_request_hash"
down_revision = "0044_skill_release_grant_idempotency"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "skill_release_publication_approvals",
        sa.Column("request_hash", sa.String(64), nullable=True),
    )
    bind = op.get_bind()
    rows = bind.execute(
        sa.text("SELECT id FROM skill_release_publication_approvals")
    ).fetchall()
    for row in rows:
        value = hashlib.sha256(f"legacy-approval:{row.id}".encode()).hexdigest()
        bind.execute(
            sa.text(
                "UPDATE skill_release_publication_approvals "
                "SET request_hash = :value WHERE id = :id"
            ),
            {"value": value, "id": row.id},
        )
    op.alter_column(
        "skill_release_publication_approvals", "request_hash", nullable=False
    )
    op.create_check_constraint(
        "ck_skill_release_approvals_request_hash",
        "skill_release_publication_approvals",
        "length(request_hash) = 64",
    )


def downgrade() -> None:
    bind = op.get_bind()
    has_approvals = bind.execute(
        sa.text("SELECT EXISTS (SELECT 1 FROM skill_release_publication_approvals)")
    ).scalar_one()
    if has_approvals:
        raise RuntimeError(
            "Cannot downgrade approval request hashes while publication approvals exist."
        )
    op.drop_constraint(
        "ck_skill_release_approvals_request_hash",
        "skill_release_publication_approvals",
        type_="check",
    )
    op.drop_column("skill_release_publication_approvals", "request_hash")
