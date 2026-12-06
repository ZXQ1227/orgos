"""Persist Candidate creation idempotency keys and request fingerprints.

Revision ID: 0034_candidate_creation_idempotency
Revises: 0033_candidate_policy_registry
"""

import sqlalchemy as sa
from alembic import op

revision = "0034_candidate_creation_idempotency"
down_revision = "0033_candidate_policy_registry"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "skill_candidates",
        sa.Column("idempotency_key", sa.String(160), nullable=True),
    )
    op.add_column(
        "skill_candidates",
        sa.Column("idempotency_request_hash", sa.String(64), nullable=True),
    )
    op.execute(
        """
        UPDATE skill_candidates
        SET idempotency_key = 'legacy:' || id::text,
            idempotency_request_hash = repeat('0', 64)
        WHERE idempotency_key IS NULL
        """
    )
    op.alter_column("skill_candidates", "idempotency_key", nullable=False)
    op.alter_column("skill_candidates", "idempotency_request_hash", nullable=False)
    op.create_check_constraint(
        "ck_skill_candidates_idempotency",
        "skill_candidates",
        "length(trim(idempotency_key)) BETWEEN 8 AND 160 "
        "AND idempotency_key = btrim(idempotency_key) "
        "AND idempotency_request_hash ~ '^[0-9a-f]{64}
    )
    op.create_unique_constraint(
        "uq_skill_candidates_org_idempotency_key",
        "skill_candidates",
        ["organization_id", "idempotency_key"],
    )
    op.execute(
        """
        CREATE FUNCTION guard_skill_candidate_idempotency_immutable()
        RETURNS trigger AS $
        BEGIN
            IF NEW.idempotency_key IS DISTINCT FROM OLD.idempotency_key
               OR NEW.idempotency_request_hash IS DISTINCT FROM OLD.idempotency_request_hash THEN
                RAISE EXCEPTION 'Skill Candidate idempotency identity is immutable';
            END IF;
            RETURN NEW;
        END;
        $ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_skill_candidate_idempotency_immutable
        BEFORE UPDATE ON skill_candidates
        FOR EACH ROW EXECUTE FUNCTION guard_skill_candidate_idempotency_immutable()
        """
    )


def downgrade() -> None:
    op.execute(
        "DROP TRIGGER IF EXISTS trg_skill_candidate_idempotency_immutable ON skill_candidates"
    )
    op.execute("DROP FUNCTION IF EXISTS guard_skill_candidate_idempotency_immutable()")
    op.drop_constraint(
        "uq_skill_candidates_org_idempotency_key",
        "skill_candidates",
        type_="unique",
    )
    op.drop_constraint(
        "ck_skill_candidates_idempotency",
        "skill_candidates",
        type_="check",
    )
    op.drop_column("skill_candidates", "idempotency_request_hash")
    op.drop_column("skill_candidates", "idempotency_key")
",
    )
    op.create_unique_constraint(
        "uq_skill_candidates_org_idempotency_key",
        "skill_candidates",
        ["organization_id", "idempotency_key"],
    )
    op.execute(
        """
        CREATE FUNCTION guard_skill_candidate_idempotency_immutable()
        RETURNS trigger AS $
        BEGIN
            IF NEW.idempotency_key IS DISTINCT FROM OLD.idempotency_key
               OR NEW.idempotency_request_hash IS DISTINCT FROM OLD.idempotency_request_hash THEN
                RAISE EXCEPTION 'Skill Candidate idempotency identity is immutable';
            END IF;
            RETURN NEW;
        END;
        $ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_skill_candidate_idempotency_immutable
        BEFORE UPDATE ON skill_candidates
        FOR EACH ROW EXECUTE FUNCTION guard_skill_candidate_idempotency_immutable()
        """
    )


def downgrade() -> None:
    op.execute(
        "DROP TRIGGER IF EXISTS trg_skill_candidate_idempotency_immutable ON skill_candidates"
    )
    op.execute("DROP FUNCTION IF EXISTS guard_skill_candidate_idempotency_immutable()")
    op.drop_constraint(
        "uq_skill_candidates_org_idempotency_key",
        "skill_candidates",
        type_="unique",
    )
    op.drop_constraint(
        "ck_skill_candidates_idempotency",
        "skill_candidates",
        type_="check",
    )
    op.drop_column("skill_candidates", "idempotency_request_hash")
    op.drop_column("skill_candidates", "idempotency_key")
