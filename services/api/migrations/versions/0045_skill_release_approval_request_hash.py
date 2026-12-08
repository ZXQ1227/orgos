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
    if rows:
        op.execute(
            "ALTER TABLE skill_release_publication_approvals "
            "DISABLE TRIGGER trg_skill_release_approvals_immutable"
        )
        try:
            for row in rows:
                value = hashlib.sha256(f"legacy-approval:{row.id}".encode()).hexdigest()
                bind.execute(
                    sa.text(
                        "UPDATE skill_release_publication_approvals "
                        "SET request_hash = :value WHERE id = :id"
                    ),
                    {"value": value, "id": row.id},
                )
        finally:
            op.execute(
                "ALTER TABLE skill_release_publication_approvals "
                "ENABLE TRIGGER trg_skill_release_approvals_immutable"
            )
    op.alter_column(
        "skill_release_publication_approvals", "request_hash", nullable=False
    )
    op.create_check_constraint(
        "ck_skill_release_approvals_request_hash",
        "skill_release_publication_approvals",
        "length(request_hash) = 64",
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


def downgrade() -> None:
    bind = op.get_bind()
    has_approvals = bind.execute(
        sa.text("SELECT EXISTS (SELECT 1 FROM skill_release_publication_approvals)")
    ).scalar_one()
    if has_approvals:
        raise RuntimeError(
            "Cannot downgrade approval request hashes while publication approvals exist."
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
                        OLD.idempotency_key)
                    IS NOT DISTINCT FROM
                    ROW(NEW.id, NEW.organization_id, NEW.release_id, NEW.release_hash, NEW.action,
                        NEW.channel, NEW.expected_channel_version, NEW.target_release_id, NEW.reason,
                        NEW.approver_issuer, NEW.approver_subject_id, NEW.created_at, NEW.expires_at,
                        NEW.idempotency_key)
            THEN RETURN NEW; END IF;
            RAISE EXCEPTION 'Skill Release approvals are immutable except single-use consumption';
        END;
        $skill_release_approval$ LANGUAGE plpgsql
    """)
    op.drop_constraint(
        "ck_skill_release_approvals_request_hash",
        "skill_release_publication_approvals",
        type_="check",
    )
    op.drop_column("skill_release_publication_approvals", "request_hash")
