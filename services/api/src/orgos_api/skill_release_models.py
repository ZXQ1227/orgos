"""Immutable, provenance-pinned Skill Release artifacts."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from orgos_api.models import Base


class SkillRelease(Base):
    """Immutable Skill artifact produced only from an approved Candidate revision."""

    __tablename__ = "skill_releases"
    __table_args__ = (
        CheckConstraint(
            "release_version > 0 AND release_schema_version > 0 "
            "AND length(candidate_content_hash) = 64 "
            "AND length(evaluation_result_hash) = 64 "
            "AND length(report_hash) = 64 AND length(release_hash) = 64",
            name="ck_skill_releases_version_hashes",
        ),
        CheckConstraint(
            "length(idempotency_key) BETWEEN 8 AND 160 "
            "AND idempotency_key = btrim(idempotency_key) "
            "AND length(request_hash) = 64",
            name="ck_skill_releases_idempotency",
        ),
        CheckConstraint(
            "length(trim(skill_code)) BETWEEN 1 AND 100 "
            "AND length(trim(created_by_issuer)) > 0 "
            "AND length(trim(created_by_subject_id)) > 0",
            name="ck_skill_releases_identity",
        ),
        ForeignKeyConstraint(
            ["candidate_id", "organization_id"],
            ["skill_candidates.id", "skill_candidates.organization_id"],
            ondelete="RESTRICT",
            name="fk_skill_releases_candidate",
        ),
        ForeignKeyConstraint(
            ["revision_id", "organization_id", "candidate_id", "candidate_revision"],
            [
                "skill_candidate_revisions.id",
                "skill_candidate_revisions.organization_id",
                "skill_candidate_revisions.candidate_id",
                "skill_candidate_revisions.revision",
            ],
            ondelete="RESTRICT",
            name="fk_skill_releases_revision",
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
            ["review_id", "organization_id", "evaluation_id"],
            [
                "skill_candidate_evaluation_reviews.id",
                "skill_candidate_evaluation_reviews.organization_id",
                "skill_candidate_evaluation_reviews.evaluation_id",
            ],
            ondelete="RESTRICT",
            name="fk_skill_releases_review",
        ),
        ForeignKeyConstraint(
            ["source_agent_id", "organization_id"],
            ["agent_instances.id", "agent_instances.organization_id"],
            ondelete="RESTRICT",
            name="fk_skill_releases_source_agent",
        ),
        UniqueConstraint(
            "organization_id", "candidate_id", "release_version",
            name="uq_skill_releases_candidate_version",
        ),
        UniqueConstraint("evaluation_id", name="uq_skill_releases_evaluation"),
        UniqueConstraint(
            "organization_id", "idempotency_key",
            name="uq_skill_releases_org_idempotency",
        ),
        UniqueConstraint("id", "organization_id", name="uq_skill_releases_id_org"),
        Index(
            "ix_skill_releases_candidate_history",
            "organization_id", "candidate_id", "created_at",
        ),
        Index(
            "ix_skill_releases_agent_created",
            "organization_id", "source_agent_id", "created_at",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    candidate_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    revision_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    candidate_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    evaluation_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    report_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    review_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    source_agent_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    skill_code: Mapped[str] = mapped_column(String(100), nullable=False)
    release_version: Mapped[int] = mapped_column(Integer, nullable=False)
    candidate_content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    evaluation_result_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    report_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    release_schema_version: Mapped[int] = mapped_column(Integer, nullable=False)
    release_payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    release_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    release_notes: Mapped[str | None] = mapped_column(Text)
    idempotency_key: Mapped[str] = mapped_column(String(160), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_by_issuer: Mapped[str] = mapped_column(String(120), nullable=False)
    created_by_subject_id: Mapped[str] = mapped_column(String(200), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
