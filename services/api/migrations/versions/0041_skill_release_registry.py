"""Add immutable Skill identities and prepared Release artifacts.

Revision ID: 0041_skill_release_registry
Revises: 0040_candidate_evaluation_review
"""
import sqlalchemy as sa
from alembic import op

revision = "0041_skill_release_registry"
down_revision = "0040_candidate_evaluation_review"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "skills",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("candidate_id", sa.Uuid(), nullable=False),
        sa.Column("owner_issuer", sa.String(120), nullable=False),
        sa.Column("owner_subject_id", sa.String(200), nullable=False),
        sa.Column("created_by_issuer", sa.String(120), nullable=False),
        sa.Column("created_by_subject_id", sa.String(200), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "length(trim(owner_issuer)) > 0 AND length(trim(owner_subject_id)) > 0",
            name="ck_skills_owner_identity",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            ondelete="CASCADE",
            name="fk_skills_organization",
        ),
        sa.ForeignKeyConstraint(
            ["candidate_id", "organization_id"],
            ["skill_candidates.id", "skill_candidates.organization_id"],
            ondelete="CASCADE",
            name="fk_skills_candidate_owner",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", "candidate_id", name="uq_skills_candidate"),
        sa.UniqueConstraint("id", "organization_id", name="uq_skills_id_org"),
    )
    op.create_table(
        "skill_releases",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("skill_id", sa.Uuid(), nullable=False),
        sa.Column("candidate_id", sa.Uuid(), nullable=False),
        sa.Column("revision_id", sa.Uuid(), nullable=False),
        sa.Column("candidate_revision", sa.Integer(), nullable=False),
        sa.Column("evaluation_id", sa.Uuid(), nullable=False),
        sa.Column("report_id", sa.Uuid(), nullable=False),
        sa.Column("review_id", sa.Uuid(), nullable=False),
        sa.Column("release_version", sa.String(32), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="prepared"),
        sa.Column("manifest_schema_version", sa.Integer(), nullable=False),
        sa.Column("manifest_json", sa.JSON(), nullable=False),
        sa.Column("manifest_hash", sa.String(64), nullable=False),
        sa.Column("package_hash", sa.String(64), nullable=False),
        sa.Column("attestation_json", sa.JSON(), nullable=False),
        sa.Column("attestation_hash", sa.String(64), nullable=False),
        sa.Column("package_bytes", sa.LargeBinary(), nullable=False),
        sa.Column("package_size", sa.Integer(), nullable=False),
        sa.Column("idempotency_key", sa.String(160), nullable=False),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("candidate_content_hash", sa.String(64), nullable=False),
        sa.Column("evaluation_result_hash", sa.String(64), nullable=False),
        sa.Column("report_hash", sa.String(64), nullable=False),
        sa.Column("prepared_by_issuer", sa.String(120), nullable=False),
        sa.Column("prepared_by_subject_id", sa.String(200), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "status IN ('prepared', 'published', 'deprecated', 'revoked')",
            name="ck_skill_releases_status",
        ),
        sa.CheckConstraint(
            "release_version ~ '^[0-9]+\\.[0-9]+\\.[0-9]+$' "
            "AND manifest_schema_version > 0 AND candidate_revision > 0",
            name="ck_skill_releases_version_schema",
        ),
        sa.CheckConstraint(
            "length(candidate_content_hash) = 64 AND length(evaluation_result_hash) = 64 "
            "AND length(report_hash) = 64 AND length(manifest_hash) = 64 "
            "AND length(package_hash) = 64 AND length(attestation_hash) = 64",
            name="ck_skill_releases_hashes",
        ),
        sa.CheckConstraint(
            "package_size BETWEEN 1 AND 262144 AND octet_length(package_bytes) = package_size",
            name="ck_skill_releases_package_size",
        ),
        sa.CheckConstraint(
            "length(idempotency_key) BETWEEN 8 AND 160 AND idempotency_key = btrim(idempotency_key) "
            "AND length(request_hash) = 64",
            name="ck_skill_releases_idempotency",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            ondelete="CASCADE",
            name="fk_skill_releases_organization",
        ),
        sa.ForeignKeyConstraint(
            ["skill_id", "organization_id"],
            ["skills.id", "skills.organization_id"],
            ondelete="CASCADE",
            name="fk_skill_releases_skill_owner",
        ),
        sa.ForeignKeyConstraint(
            ["candidate_id", "organization_id"],
            ["skill_candidates.id", "skill_candidates.organization_id"],
            ondelete="RESTRICT",
            name="fk_skill_releases_candidate_owner",
        ),
        sa.ForeignKeyConstraint(
            ["revision_id", "organization_id", "candidate_id", "candidate_revision"],
            [
                "skill_candidate_revisions.id", "skill_candidate_revisions.organization_id",
                "skill_candidate_revisions.candidate_id", "skill_candidate_revisions.revision",
            ],
            ondelete="RESTRICT",
            name="fk_skill_releases_revision_owner",
        ),
        sa.ForeignKeyConstraint(
            ["evaluation_id", "organization_id"],
            ["skill_candidate_evaluations.id", "skill_candidate_evaluations.organization_id"],
            ondelete="RESTRICT",
            name="fk_skill_releases_evaluation",
        ),
        sa.ForeignKeyConstraint(
            ["report_id", "organization_id", "evaluation_id"],
            [
                "skill_candidate_evaluation_reports.id",
                "skill_candidate_evaluation_reports.organization_id",
                "skill_candidate_evaluation_reports.evaluation_id",
            ],
            ondelete="RESTRICT",
            name="fk_skill_releases_report",
        ),
        sa.ForeignKeyConstraint(
            ["review_id"],
            ["skill_candidate_evaluation_reviews.id"],
            ondelete="RESTRICT",
            name="fk_skill_releases_review",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("evaluation_id", name="uq_skill_releases_evaluation"),
        sa.UniqueConstraint(
            "organization_id", "candidate_id", "idempotency_key",
            name="uq_skill_releases_idempotency",
        ),
        sa.UniqueConstraint(
            "candidate_id", "candidate_revision", name="uq_skill_releases_candidate_revision"
        ),
        sa.UniqueConstraint("skill_id", "release_version", name="uq_skill_releases_version"),
        sa.UniqueConstraint("id", "organization_id", name="uq_skill_releases_id_org"),
    )
    op.create_index(
        "ix_skill_releases_org_skill_status",
        "skill_releases",
        ["organization_id", "skill_id", "status"],
    )

    op.execute(
        """
        CREATE FUNCTION prevent_skill_identity_mutation()
        RETURNS trigger AS $skill_identity$
        BEGIN
            IF TG_OP = 'DELETE' AND pg_trigger_depth() > 1 THEN
                RETURN OLD;
            END IF;
            RAISE EXCEPTION 'Skill identity records are immutable';
        END;
        $skill_identity$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_skills_immutable
        BEFORE UPDATE OR DELETE ON skills
        FOR EACH ROW EXECUTE FUNCTION prevent_skill_identity_mutation()
        """
    )
    op.execute(
        """
        CREATE FUNCTION guard_skill_release_mutation()
        RETURNS trigger AS $skill_release$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                IF pg_trigger_depth() > 1 THEN
                    RETURN OLD;
                END IF;
                RAISE EXCEPTION 'Skill Release history is immutable';
            END IF;
            IF OLD.manifest_json::text IS DISTINCT FROM NEW.manifest_json::text
                OR OLD.attestation_json::text IS DISTINCT FROM NEW.attestation_json::text
                OR ROW(
                    OLD.id, OLD.organization_id, OLD.skill_id, OLD.candidate_id,
                    OLD.revision_id, OLD.candidate_revision, OLD.evaluation_id,
                    OLD.report_id, OLD.review_id, OLD.release_version,
                    OLD.manifest_schema_version, OLD.manifest_hash,
                    OLD.package_hash, OLD.attestation_hash, OLD.package_bytes,
                    OLD.package_size, OLD.idempotency_key, OLD.request_hash,
                    OLD.candidate_content_hash, OLD.evaluation_result_hash, OLD.report_hash,
                    OLD.prepared_by_issuer, OLD.prepared_by_subject_id, OLD.created_at
                ) IS DISTINCT FROM ROW(
                    NEW.id, NEW.organization_id, NEW.skill_id, NEW.candidate_id,
                    NEW.revision_id, NEW.candidate_revision, NEW.evaluation_id,
                    NEW.report_id, NEW.review_id, NEW.release_version,
                    NEW.manifest_schema_version, NEW.manifest_hash,
                    NEW.package_hash, NEW.attestation_hash, NEW.package_bytes,
                    NEW.package_size, NEW.idempotency_key, NEW.request_hash,
                    NEW.candidate_content_hash, NEW.evaluation_result_hash, NEW.report_hash,
                    NEW.prepared_by_issuer, NEW.prepared_by_subject_id, NEW.created_at
                ) THEN
                RAISE EXCEPTION 'Skill Release package and provenance are immutable';
            END IF;
            IF NEW.status <> OLD.status THEN
                RAISE EXCEPTION 'Skill Release state transitions require the P3.5.2 governed command path';
            END IF;
            RETURN NEW;
        END;
        $skill_release$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_skill_releases_immutable
        BEFORE UPDATE OR DELETE ON skill_releases
        FOR EACH ROW EXECUTE FUNCTION guard_skill_release_mutation()
        """
    )


def downgrade() -> None:
    bind = op.get_bind()
    has_history = bind.execute(
        sa.text(
            "SELECT EXISTS (SELECT 1 FROM skills) "
            "OR EXISTS (SELECT 1 FROM skill_releases)"
        )
    ).scalar_one()
    if has_history:
        raise RuntimeError(
            "Cannot downgrade Skill Release registry while Skill identity or Release history exists."
        )
    op.execute("DROP TRIGGER IF EXISTS trg_skill_releases_immutable ON skill_releases")
    op.execute("DROP FUNCTION IF EXISTS guard_skill_release_mutation()")
    op.execute("DROP TRIGGER IF EXISTS trg_skills_immutable ON skills")
    op.execute("DROP FUNCTION IF EXISTS prevent_skill_identity_mutation()")
    op.drop_index("ix_skill_releases_org_skill_status", table_name="skill_releases")
    op.drop_table("skill_releases")
    op.drop_table("skills")
