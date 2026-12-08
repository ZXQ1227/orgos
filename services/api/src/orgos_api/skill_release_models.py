"""Immutable Skill identity and content-addressed Release artifacts."""
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    LargeBinary,
    String,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from orgos_api.models import Base


class Skill(Base):
    """Stable identity for one governed Candidate lineage."""

    __tablename__ = "skills"
    __table_args__ = (
        CheckConstraint(
            "length(trim(owner_issuer)) > 0 AND length(trim(owner_subject_id)) > 0",
            name="ck_skills_owner_identity",
        ),
        ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            ondelete="CASCADE",
            name="fk_skills_organization",
        ),
        ForeignKeyConstraint(
            ["candidate_id", "organization_id"],
            ["skill_candidates.id", "skill_candidates.organization_id"],
            ondelete="CASCADE",
            name="fk_skills_candidate_owner",
        ),
        UniqueConstraint("organization_id", "candidate_id", name="uq_skills_candidate"),
        UniqueConstraint("id", "organization_id", name="uq_skills_id_org"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    candidate_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    owner_issuer: Mapped[str] = mapped_column(String(120), nullable=False)
    owner_subject_id: Mapped[str] = mapped_column(String(200), nullable=False)
    created_by_issuer: Mapped[str] = mapped_column(String(120), nullable=False)
    created_by_subject_id: Mapped[str] = mapped_column(String(200), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class SkillRelease(Base):
    """Immutable package snapshot; only its governed lifecycle status may transition."""

    __tablename__ = "skill_releases"
    __table_args__ = (
        CheckConstraint(
            "status IN ('prepared', 'published', 'deprecated', 'revoked')",
            name="ck_skill_releases_status",
        ),
        CheckConstraint(
            "release_version ~ '^[0-9]+\\.[0-9]+\\.[0-9]+$' "
            "AND manifest_schema_version > 0 AND candidate_revision > 0",
            name="ck_skill_releases_version_schema",
        ),
        CheckConstraint(
            "length(candidate_content_hash) = 64 AND length(evaluation_result_hash) = 64 "
            "AND length(report_hash) = 64 AND length(manifest_hash) = 64 "
            "AND length(package_hash) = 64 AND length(attestation_hash) = 64",
            name="ck_skill_releases_hashes",
        ),
        CheckConstraint(
            "package_size BETWEEN 1 AND 262144 AND octet_length(package_bytes) = package_size",
            name="ck_skill_releases_package_size",
        ),
        CheckConstraint(
            "length(idempotency_key) BETWEEN 8 AND 160 AND idempotency_key = btrim(idempotency_key) "
            "AND length(request_hash) = 64",
            name="ck_skill_releases_idempotency",
        ),
        ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            ondelete="CASCADE",
            name="fk_skill_releases_organization",
        ),
        ForeignKeyConstraint(
            ["skill_id", "organization_id"],
            ["skills.id", "skills.organization_id"],
            ondelete="CASCADE",
            name="fk_skill_releases_skill_owner",
        ),
        ForeignKeyConstraint(
            ["candidate_id", "organization_id"],
            ["skill_candidates.id", "skill_candidates.organization_id"],
            ondelete="RESTRICT",
            name="fk_skill_releases_candidate_owner",
        ),
        ForeignKeyConstraint(
            ["revision_id", "organization_id", "candidate_id", "candidate_revision"],
            [
                "skill_candidate_revisions.id", "skill_candidate_revisions.organization_id",
                "skill_candidate_revisions.candidate_id", "skill_candidate_revisions.revision",
            ],
            ondelete="RESTRICT",
            name="fk_skill_releases_revision_owner",
        ),
        ForeignKeyConstraint(
            ["evaluation_id", "organization_id"],
            ["skill_candidate_evaluations.id", "skill_candidate_evaluations.organization_id"],
            ondelete="RESTRICT",
            name="fk_skill_releases_evaluation",
        ),
        ForeignKeyConstraint(
            ["report_id", "organization_id", "evaluation_id"],
            [
                "skill_candidate_evaluation_reports.id",
                "skill_candidate_evaluation_reports.organization_id",
                "skill_candidate_evaluation_reports.evaluation_id",
            ],
            ondelete="RESTRICT",
            name="fk_skill_releases_report",
        ),
        ForeignKeyConstraint(
            ["review_id"],
            ["skill_candidate_evaluation_reviews.id"],
            ondelete="RESTRICT",
            name="fk_skill_releases_review",
        ),
        UniqueConstraint("evaluation_id", name="uq_skill_releases_evaluation"),
        UniqueConstraint(
            "organization_id", "candidate_id", "idempotency_key",
            name="uq_skill_releases_idempotency",
        ),
        UniqueConstraint("candidate_id", "candidate_revision", name="uq_skill_releases_candidate_revision"),
        UniqueConstraint("skill_id", "release_version", name="uq_skill_releases_version"),
        UniqueConstraint("id", "organization_id", name="uq_skill_releases_id_org"),
        UniqueConstraint("id", "organization_id", "skill_id", name="uq_skill_releases_id_org_skill"),
        Index(
            "ix_skill_releases_org_skill_status",
            "organization_id", "skill_id", "status",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    skill_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    candidate_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    revision_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    candidate_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    evaluation_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    report_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    review_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    release_version: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(
        String(24), default="prepared", server_default="prepared", nullable=False
    )
    manifest_schema_version: Mapped[int] = mapped_column(Integer, nullable=False)
    manifest_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    manifest_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    package_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    attestation_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    attestation_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    package_bytes: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    package_size: Mapped[int] = mapped_column(Integer, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(160), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    candidate_content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    evaluation_result_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    report_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    prepared_by_issuer: Mapped[str] = mapped_column(String(120), nullable=False)
    prepared_by_subject_id: Mapped[str] = mapped_column(String(200), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
