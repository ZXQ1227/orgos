"""Add Memory logical deletion and purge provenance.

Revision ID: 0037_memory_deletion
Revises: 0036_experience_user_agent_owner
"""
import sqlalchemy as sa
from alembic import op

revision = "0037_memory_deletion"
down_revision = "0036_experience_user_agent_owner"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    DO $
    DECLARE status_constraint text;
    BEGIN
        SELECT conname INTO status_constraint
        FROM pg_constraint
        WHERE conrelid = 'memory_records'::regclass
          AND contype = 'c'
          AND pg_get_constraintdef(oid) LIKE '%active%'
          AND pg_get_constraintdef(oid) LIKE '%revoked%'
          AND pg_get_constraintdef(oid) LIKE '%archived%'
          AND pg_get_constraintdef(oid) LIKE '%expired%';
        IF status_constraint IS NOT NULL THEN
            EXECUTE format('ALTER TABLE memory_records DROP CONSTRAINT %I', status_constraint);
        END IF;
    END $memory$;
    """)
    op.create_check_constraint(
        "ck_memory_records_status",
        "memory_records",
        "status IN ('active', 'revoked', 'archived', 'expired', 'deleted')",
    )
    op.add_column(
        "memory_records",
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "memory_records",
        sa.Column("deleted_by_type", sa.String(24), nullable=True),
    )
    op.add_column(
        "memory_records",
        sa.Column("deleted_by_id", sa.String(200), nullable=True),
    )
    op.add_column(
        "memory_records",
        sa.Column("deletion_reason", sa.Text(), nullable=True),
    )
    op.create_check_constraint(
        "ck_memory_records_deleted_metadata",
        "memory_records",
        "(status = 'deleted' AND deleted_at IS NOT NULL AND "
        "deleted_by_type IS NOT NULL AND deleted_by_id IS NOT NULL "
        "AND deletion_reason IS NOT NULL) OR "
        "(status <> 'deleted' AND deleted_at IS NULL AND "
        "deleted_by_type IS NULL AND deleted_by_id IS NULL AND deletion_reason IS NULL)",
    )


def downgrade() -> None:
    op.drop_constraint("ck_memory_records_deleted_metadata", "memory_records", type_="check")
    op.drop_column("memory_records", "deletion_reason")
    op.drop_column("memory_records", "deleted_by_id")
    op.drop_column("memory_records", "deleted_by_type")
    op.drop_column("memory_records", "deleted_at")
    op.drop_constraint("ck_memory_records_status", "memory_records", type_="check")
    op.create_check_constraint(
        "ck_memory_records_status",
        "memory_records",
        "status IN ('active', 'revoked', 'archived', 'expired')",
    )
