"""Harden lifecycle ordering, review/binding uniqueness, and channel identity guard.

Revision ID: 0049_governance_acceptance_fixes
Revises: 0048_skill_release_approval_invalidation
"""
import sqlalchemy as sa
from alembic import op

revision = "0049_governance_acceptance_fixes"
down_revision = "0048_skill_release_approval_invalidation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "uq_experience_owner_bindings_active_user_agent",
        "experience_owner_bindings",
        ["organization_id", "user_agent_id"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )
    op.create_unique_constraint(
        "uq_candidate_evaluation_reviews_candidate_revision",
        "skill_candidate_evaluation_reviews",
        ["organization_id", "candidate_id", "revision_id"],
    )
    op.add_column(
        "skill_release_lifecycle_events",
        sa.Column("sequence_no", sa.BigInteger(), sa.Identity(always=False), nullable=False),
    )
    op.create_index(
        "ix_skill_release_lifecycle_events_order",
        "skill_release_lifecycle_events",
        ["organization_id", "release_id", "sequence_no"],
    )
    op.execute("""
        CREATE OR REPLACE FUNCTION guard_skill_release_channel_projection()
        RETURNS trigger AS $skill_release_channel$
        BEGIN
            IF TG_OP = 'INSERT'
                AND NEW.version = 0
                AND NEW.current_release_id IS NULL
            THEN RETURN NEW; END IF;
            IF TG_OP = 'UPDATE'
                AND ROW(OLD.id, OLD.organization_id, OLD.skill_id, OLD.channel)
                    IS NOT DISTINCT FROM
                    ROW(NEW.id, NEW.organization_id, NEW.skill_id, NEW.channel)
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


def downgrade() -> None:
    bind = op.get_bind()
    has_events = bind.execute(
        sa.text("SELECT EXISTS (SELECT 1 FROM skill_release_lifecycle_events)")
    ).scalar_one()
    if has_events:
        raise RuntimeError(
            "Cannot remove lifecycle event sequence ordering while lifecycle events exist."
        )
    op.execute("""
        CREATE OR REPLACE FUNCTION guard_skill_release_channel_projection()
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
    op.drop_index(
        "ix_skill_release_lifecycle_events_order",
        table_name="skill_release_lifecycle_events",
    )
    op.drop_column("skill_release_lifecycle_events", "sequence_no")
    op.drop_constraint(
        "uq_candidate_evaluation_reviews_candidate_revision",
        "skill_candidate_evaluation_reviews",
        type_="unique",
    )
    op.drop_index(
        "uq_experience_owner_bindings_active_user_agent",
        table_name="experience_owner_bindings",
    )
