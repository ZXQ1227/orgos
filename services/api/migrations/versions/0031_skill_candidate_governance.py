"""Add provenance-bound, non-executable Skill Candidate governance records.

Revision ID: 0031_skill_candidate_governance
Revises: 0030_experience_assessments
"""

import sqlalchemy as sa
from alembic import op

revision = "0031_skill_candidate_governance"
down_revision = "0030_experience_assessments"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_agent_instances_id_organization",
        "agent_instances",
        ["id", "organization_id"],
    )
    op.create_unique_constraint(
        "uq_experiences_candidate_provenance",
        "experiences",
        [
            "id",
            "organization_id",
            "owner_issuer",
            "owner_subject_id",
            "owner_actor_type",
            "source_agent_id",
        ],
    )
    op.create_unique_constraint(
        "uq_experience_assessments_candidate_source",
        "experience_assessments",
        [
            "id",
            "organization_id",
            "experience_id",
            "experience_version",
            "content_hash",
            "occurrence_set_hash",
            "assessment_hash",
            "assessment_schema_version",
            "scoring_policy_version",
            "integrity_status",
        ],
    )

    op.create_table(
        "skill_candidates",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("experience_id", sa.Uuid(), nullable=False),
        sa.Column("assessment_id", sa.Uuid(), nullable=False),
        sa.Column("source_agent_id", sa.Uuid(), nullable=False),
        sa.Column("owner_issuer", sa.String(120), nullable=False),
        sa.Column("owner_subject_id", sa.String(200), nullable=False),
        sa.Column("owner_actor_type", sa.String(24), nullable=False),
        sa.Column("source_experience_version", sa.Integer(), nullable=False),
        sa.Column("source_content_hash", sa.String(64), nullable=False),
        sa.Column("source_occurrence_set_hash", sa.String(64), nullable=False),
        sa.Column("source_assessment_hash", sa.String(64), nullable=False),
        sa.Column("source_assessment_schema_version", sa.Integer(), nullable=False),
        sa.Column("source_scoring_policy_version", sa.String(80), nullable=False),
        sa.Column("source_integrity_status", sa.String(16), nullable=False),
        sa.Column("candidate_policy_version", sa.String(80), nullable=False),
        sa.Column("status", sa.String(32), server_default="draft", nullable=False),
        sa.Column("current_revision", sa.Integer(), server_default="1", nullable=False),
        sa.Column("created_by_issuer", sa.String(120), nullable=False),
        sa.Column("created_by_subject_id", sa.String(200), nullable=False),
        sa.Column("created_by_actor_type", sa.String(24), nullable=False),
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
            "status IN ('draft', 'in_review', 'approved_for_evaluation', "
            "'rejected', 'superseded')",
            name="ck_skill_candidates_status",
        ),
        sa.CheckConstraint(
            "length(trim(candidate_policy_version)) > 0 "
            "AND length(trim(owner_issuer)) > 0 "
            "AND length(trim(owner_subject_id)) > 0",
            name="ck_skill_candidates_provenance_nonempty",
        ),
        sa.CheckConstraint(
            "source_experience_version > 0 "
            "AND source_assessment_schema_version > 0 "
            "AND current_revision > 0",
            name="ck_skill_candidates_positive_versions",
        ),
        sa.CheckConstraint(
            "length(source_content_hash) = 64 "
            "AND length(source_occurrence_set_hash) = 64 "
            "AND length(source_assessment_hash) = 64",
            name="ck_skill_candidates_source_hash_lengths",
        ),
        sa.CheckConstraint(
            "source_integrity_status = 'verified'",
            name="ck_skill_candidates_verified_source_only",
        ),
        sa.CheckConstraint(
            "length(trim(source_scoring_policy_version)) > 0",
            name="ck_skill_candidates_scoring_policy_nonempty",
        ),
        sa.CheckConstraint(
            "length(trim(created_by_issuer)) > 0 "
            "AND length(trim(created_by_subject_id)) > 0 "
            "AND created_by_actor_type = 'human'",
            name="ck_skill_candidates_human_creator",
        ),
        sa.ForeignKeyConstraint(
            [
                "experience_id",
                "organization_id",
                "owner_issuer",
                "owner_subject_id",
                "owner_actor_type",
                "source_agent_id",
            ],
            [
                "experiences.id",
                "experiences.organization_id",
                "experiences.owner_issuer",
                "experiences.owner_subject_id",
                "experiences.owner_actor_type",
                "experiences.source_agent_id",
            ],
            ondelete="CASCADE",
            name="fk_skill_candidates_experience_provenance",
        ),
        sa.ForeignKeyConstraint(
            ["source_agent_id", "organization_id"],
            ["agent_instances.id", "agent_instances.organization_id"],
            ondelete="CASCADE",
            name="fk_skill_candidates_source_agent_org",
        ),
        sa.ForeignKeyConstraint(
            [
                "assessment_id",
                "organization_id",
                "experience_id",
                "source_experience_version",
                "source_content_hash",
                "source_occurrence_set_hash",
                "source_assessment_hash",
                "source_assessment_schema_version",
                "source_scoring_policy_version",
                "source_integrity_status",
            ],
            [
                "experience_assessments.id",
                "experience_assessments.organization_id",
                "experience_assessments.experience_id",
                "experience_assessments.experience_version",
                "experience_assessments.content_hash",
                "experience_assessments.occurrence_set_hash",
                "experience_assessments.assessment_hash",
                "experience_assessments.assessment_schema_version",
                "experience_assessments.scoring_policy_version",
                "experience_assessments.integrity_status",
            ],
            ondelete="CASCADE",
            name="fk_skill_candidates_assessment_snapshot",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "organization_id",
            "experience_id",
            "assessment_id",
            "candidate_policy_version",
            name="uq_skill_candidates_source_policy",
        ),
        sa.UniqueConstraint(
            "id",
            "organization_id",
            name="uq_skill_candidates_id_org",
        ),
    )
    op.create_index(
        "ix_skill_candidates_owner_status_created",
        "skill_candidates",
        [
            "organization_id",
            "owner_issuer",
            "owner_subject_id",
            "status",
            "created_at",
        ],
    )

    op.create_table(
        "skill_candidate_revisions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("candidate_id", sa.Uuid(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("schema_version", sa.Integer(), nullable=False),
        sa.Column("proposal_json", sa.JSON(), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("created_by_issuer", sa.String(120), nullable=False),
        sa.Column("created_by_subject_id", sa.String(200), nullable=False),
        sa.Column("created_by_actor_type", sa.String(24), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "revision > 0 AND schema_version > 0",
            name="ck_skill_candidate_revisions_versions",
        ),
        sa.CheckConstraint(
            "length(content_hash) = 64",
            name="ck_skill_candidate_revisions_hash_length",
        ),
        sa.CheckConstraint(
            "length(trim(created_by_issuer)) > 0 "
            "AND length(trim(created_by_subject_id)) > 0 "
            "AND created_by_actor_type = 'human'",
            name="ck_skill_candidate_revisions_human_author",
        ),
        sa.ForeignKeyConstraint(
            ["candidate_id", "organization_id"],
            ["skill_candidates.id", "skill_candidates.organization_id"],
            ondelete="CASCADE",
            name="fk_skill_candidate_revisions_candidate_owner",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "candidate_id",
            "organization_id",
            "revision",
            name="uq_skill_candidate_revisions_number",
        ),
        sa.UniqueConstraint(
            "id",
            "organization_id",
            "candidate_id",
            name="uq_skill_candidate_revisions_id_owner",
        ),
    )
    op.create_index(
        "ix_skill_candidate_revisions_candidate_created",
        "skill_candidate_revisions",
        ["organization_id", "candidate_id", "created_at"],
    )

    op.create_unique_constraint(
        "uq_skill_candidate_revisions_id_owner_number",
        "skill_candidate_revisions",
        ["id", "organization_id", "candidate_id", "revision"],
    )
    op.create_foreign_key(
        "fk_skill_candidates_current_revision",
        "skill_candidates",
        "skill_candidate_revisions",
        ["id", "organization_id", "current_revision"],
        ["candidate_id", "organization_id", "revision"],
        deferrable=True,
        initially="DEFERRED",
    )

    op.create_table(
        "skill_candidate_decisions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("candidate_id", sa.Uuid(), nullable=False),
        sa.Column("revision_id", sa.Uuid(), nullable=False),
        sa.Column("expected_revision", sa.Integer(), nullable=False),
        sa.Column("decision_type", sa.String(32), nullable=False),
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
            "decision_type IN ('submitted', 'approved_for_evaluation', "
            "'rejected', 'superseded')",
            name="ck_skill_candidate_decisions_type",
        ),
        sa.CheckConstraint(
            "expected_revision > 0",
            name="ck_skill_candidate_decisions_revision",
        ),
        sa.CheckConstraint(
            "length(trim(actor_issuer)) > 0 "
            "AND length(trim(actor_subject_id)) > 0 "
            "AND actor_type = 'human'",
            name="ck_skill_candidate_decisions_human_actor",
        ),
        sa.CheckConstraint(
            "decision_type != 'rejected' "
            "OR length(trim(coalesce(reason, ''))) > 0",
            name="ck_skill_candidate_decisions_rejection_reason",
        ),
        sa.ForeignKeyConstraint(
            ["candidate_id", "organization_id"],
            ["skill_candidates.id", "skill_candidates.organization_id"],
            ondelete="CASCADE",
            name="fk_skill_candidate_decisions_candidate_owner",
        ),
        sa.ForeignKeyConstraint(
            ["revision_id", "organization_id", "candidate_id", "expected_revision"],
            [
                "skill_candidate_revisions.id",
                "skill_candidate_revisions.organization_id",
                "skill_candidate_revisions.candidate_id",
                "skill_candidate_revisions.revision",
            ],
            ondelete="CASCADE",
            name="fk_skill_candidate_decisions_revision_owner",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_skill_candidate_decisions_history",
        "skill_candidate_decisions",
        ["organization_id", "candidate_id", "created_at"],
    )

    op.execute(
        sa.text(
            """
            CREATE OR REPLACE FUNCTION public.orgos_guard_skill_candidate_source()
            RETURNS trigger
            LANGUAGE plpgsql
            AS $$
            BEGIN
                IF ROW(
                    NEW.organization_id, NEW.experience_id, NEW.assessment_id,
                    NEW.source_agent_id, NEW.owner_issuer, NEW.owner_subject_id,
                    NEW.owner_actor_type, NEW.source_experience_version,
                    NEW.source_content_hash, NEW.source_occurrence_set_hash,
                    NEW.source_assessment_hash, NEW.source_assessment_schema_version,
                    NEW.source_scoring_policy_version, NEW.source_integrity_status,
                    NEW.candidate_policy_version, NEW.created_by_issuer,
                    NEW.created_by_subject_id, NEW.created_by_actor_type, NEW.created_at
                ) IS DISTINCT FROM ROW(
                    OLD.organization_id, OLD.experience_id, OLD.assessment_id,
                    OLD.source_agent_id, OLD.owner_issuer, OLD.owner_subject_id,
                    OLD.owner_actor_type, OLD.source_experience_version,
                    OLD.source_content_hash, OLD.source_occurrence_set_hash,
                    OLD.source_assessment_hash, OLD.source_assessment_schema_version,
                    OLD.source_scoring_policy_version, OLD.source_integrity_status,
                    OLD.candidate_policy_version, OLD.created_by_issuer,
                    OLD.created_by_subject_id, OLD.created_by_actor_type, OLD.created_at
                ) THEN
                    RAISE EXCEPTION 'SkillCandidate source provenance is immutable'
                        USING ERRCODE = '55000';
                END IF;
                RETURN NEW;
            END;
            $$;
            """
        )
    )
    op.execute(
        sa.text(
            """
            CREATE TRIGGER trg_skill_candidates_source_immutable
            BEFORE UPDATE ON public.skill_candidates
            FOR EACH ROW
            EXECUTE FUNCTION public.orgos_guard_skill_candidate_source()
            """
        )
    )
    op.execute(
        sa.text(
            """
            CREATE OR REPLACE FUNCTION public.orgos_reject_skill_candidate_immutable_update()
            RETURNS trigger
            LANGUAGE plpgsql
            AS $$
            BEGIN
                RAISE EXCEPTION 'Skill Candidate revision and decision rows are immutable'
                    USING ERRCODE = '55000';
            END;
            $$;
            """
        )
    )
    for table, trigger in (
        ("skill_candidate_revisions", "trg_skill_candidate_revisions_immutable"),
        ("skill_candidate_decisions", "trg_skill_candidate_decisions_immutable"),
    ):
        op.execute(
            sa.text(
                f"""
                CREATE TRIGGER {trigger}
                BEFORE UPDATE ON public.{table}
                FOR EACH ROW
                EXECUTE FUNCTION public.orgos_reject_skill_candidate_immutable_update()
                """
            )
        )


def downgrade() -> None:
    op.execute(
        "DROP TRIGGER IF EXISTS trg_skill_candidate_decisions_immutable "
        "ON public.skill_candidate_decisions"
    )
    op.execute(
        "DROP TRIGGER IF EXISTS trg_skill_candidate_revisions_immutable "
        "ON public.skill_candidate_revisions"
    )
    op.execute(
        "DROP FUNCTION IF EXISTS public.orgos_reject_skill_candidate_immutable_update()"
    )
    op.execute(
        "DROP TRIGGER IF EXISTS trg_skill_candidates_source_immutable "
        "ON public.skill_candidates"
    )
    op.execute("DROP FUNCTION IF EXISTS public.orgos_guard_skill_candidate_source()")

    op.drop_index(
        "ix_skill_candidate_decisions_history",
        table_name="skill_candidate_decisions",
    )
    op.drop_table("skill_candidate_decisions")
    op.drop_constraint(
        "fk_skill_candidates_current_revision",
        "skill_candidates",
        type_="foreignkey",
    )
    op.drop_constraint(
        "uq_skill_candidate_revisions_id_owner_number",
        "skill_candidate_revisions",
        type_="unique",
    )
    op.drop_index(
        "ix_skill_candidate_revisions_candidate_created",
        table_name="skill_candidate_revisions",
    )
    op.drop_table("skill_candidate_revisions")
    op.drop_index(
        "ix_skill_candidates_owner_status_created",
        table_name="skill_candidates",
    )
    op.drop_table("skill_candidates")

    op.drop_constraint(
        "uq_experience_assessments_candidate_source",
        "experience_assessments",
        type_="unique",
    )
    op.drop_constraint(
        "uq_experiences_candidate_provenance",
        "experiences",
        type_="unique",
    )
    op.drop_constraint(
        "uq_agent_instances_id_organization",
        "agent_instances",
        type_="unique",
    )
