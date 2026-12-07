"""Protect Release grants and Channel projections at the database boundary.

Revision ID: 0046_skill_release_governance_guards
Revises: 0045_skill_release_approval_request_hash
"""
import sqlalchemy as sa
from alembic import op

revision = "0046_skill_release_governance_guards"
down_revision = "0045_skill_release_approval_request_hash"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE FUNCTION guard_skill_release_governance_grant_mutation()
        RETURNS trigger AS $skill_release_grant$
        BEGIN
            IF TG_OP = 'UPDATE'
                AND OLD.status = 'active'
                AND NEW.status = 'revoked'
                AND ROW(OLD.id, OLD.organization_id, OLD.release_id, OLD.permission,
                        OLD.grantee_issuer, OLD.grantee_subject_id, OLD.granted_by_issuer,
                        OLD.granted_by_subject_id, OLD.created_at, OLD.idempotency_key)
                    IS NOT DISTINCT FROM
                    ROW(NEW.id, NEW.organization_id, NEW.release_id, NEW.permission,
                        NEW.grantee_issuer, NEW.grantee_subject_id, NEW.granted_by_issuer,
                        NEW.granted_by_subject_id, NEW.created_at, NEW.idempotency_key)
                AND NEW.revoked_at IS NOT NULL
                AND NEW.revoked_by_issuer IS NOT NULL
                AND NEW.revoked_by_subject_id IS NOT NULL
            THEN RETURN NEW; END IF;
            RAISE EXCEPTION 'Skill Release grants are immutable except one-way revocation';
        END;
        $skill_release_grant$ LANGUAGE plpgsql
    """)
    op.execute("""
        CREATE TRIGGER trg_skill_release_governance_grants_immutable
        BEFORE UPDATE OR DELETE ON skill_release_governance_grants
        FOR EACH ROW EXECUTE FUNCTION guard_skill_release_governance_grant_mutation()
    """)

    op.execute("""
        CREATE FUNCTION guard_skill_release_channel_projection()
        RETURNS trigger AS $skill_release_channel$
        BEGIN
            IF TG_OP = 'INSERT'
                AND NEW.version = 0
                AND NEW.current_release_id IS NULL
            THEN RETURN NEW; END IF;
            IF TG_OP = 'UPDATE'
                AND NEW.version = OLD.version + 1
                AND NEW.current_release_id IS DISTINCT FROM OLD.current_release_id
                AND (
                    (
                        NEW.current_release_id IS NOT NULL
                        AND EXISTS (
                            SELECT 1
                            FROM skill_release_lifecycle_events AS event
                            WHERE event.organization_id = OLD.organization_id
                                AND event.skill_id = OLD.skill_id
                                AND event.channel = OLD.channel
                                AND event.event_type IN ('published', 'rollback')
                                AND event.release_id = NEW.current_release_id
                                AND event.expected_channel_version = OLD.version
                                AND event.resulting_channel_version = NEW.version
                        )
                    )
                    OR (
                        NEW.current_release_id IS NULL
                        AND OLD.current_release_id IS NOT NULL
                        AND EXISTS (
                            SELECT 1
                            FROM skill_release_lifecycle_events AS event
                            WHERE event.organization_id = OLD.organization_id
                                AND event.skill_id = OLD.skill_id
                                AND event.channel = OLD.channel
                                AND event.event_type = 'revoked'
                                AND event.release_id = OLD.current_release_id
                                AND event.expected_channel_version = OLD.version
                                AND event.resulting_channel_version = NEW.version
                        )
                    )
                )
            THEN RETURN NEW; END IF;
            RAISE EXCEPTION 'Skill Release Channel projection requires a matching lifecycle event';
        END;
        $skill_release_channel$ LANGUAGE plpgsql
    """)
    op.execute("""
        CREATE TRIGGER trg_skill_release_channels_event_bound
        BEFORE INSERT OR UPDATE OR DELETE ON skill_release_channels
        FOR EACH ROW EXECUTE FUNCTION guard_skill_release_channel_projection()
    """)


def downgrade() -> None:
    bind = op.get_bind()
    has_governance_state = bind.execute(
        sa.text(
            "SELECT EXISTS (SELECT 1 FROM skill_release_governance_grants) "
            "OR EXISTS (SELECT 1 FROM skill_release_channels)"
        )
    ).scalar_one()
    if has_governance_state:
        raise RuntimeError(
            "Cannot remove Release governance guards while grants or Channel projections exist."
        )
    op.execute(
        "DROP TRIGGER IF EXISTS trg_skill_release_channels_event_bound "
        "ON skill_release_channels"
    )
    op.execute("DROP FUNCTION IF EXISTS guard_skill_release_channel_projection()")
    op.execute(
        "DROP TRIGGER IF EXISTS trg_skill_release_governance_grants_immutable "
        "ON skill_release_governance_grants"
    )
    op.execute("DROP FUNCTION IF EXISTS guard_skill_release_governance_grant_mutation()")
