"""Immutable report and human decision records for Candidate Evaluation."""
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


class SkillCandidateEvaluationReport(Base):
    __tablename__ = "skill_candidate_evaluation_reports"
    __table_args__ = (
        CheckConstraint(
            "report_schema_version > 0 AND length(report_hash) = 64 "
            "AND length(candidate_content_hash) = 64 "
            "AND length(evaluation_result_hash) = 64",
            name="ck_candidate_evaluation_reports_version_hash",
        ),
        ForeignKeyConstraint(
            ["evaluation_id", "organization_id"],
            ["skill_candidate_evaluations.id", "skill_candidate_evaluations.organization_id"],
            ondelete="CASCADE",
            name="fk_candidate_evaluation_reports_evaluation",
        ),
        ForeignKeyConstraint(
            ["candidate_id", "organization_id"],
            ["skill_candidates.id", "skill_candidates.organization_id"],
            ondelete="CASCADE",
            name="fk_candidate_evaluation_reports_candidate",
        ),
        ForeignKeyConstraint(
            ["revision_id", "organization_id", "candidate_id", "candidate_revision"],
            [
                "skill_candidate_revisions.id", "skill_candidate_revisions.organization_id",
                "skill_candidate_revisions.candidate_id", "skill_candidate_revisions.revision",
            ],
            ondelete="CASCADE",
            name="fk_candidate_evaluation_reports_revision",
        ),
        UniqueConstraint("evaluation_id", name="uq_candidate_evaluation_reports_evaluation"),
        UniqueConstraint(
            "id", "organization_id", "evaluation_id",
            name="uq_candidate_evaluation_reports_id_org_evaluation",
        ),
        Index(
            "ix_candidate_evaluation_reports_org_created",
            "organization_id", "created_at",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    evaluation_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    candidate_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    revision_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    candidate_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    candidate_content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    evaluation_result_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    report_schema_version: Mapped[int] = mapped_column(Integer, nullable=False)
    report_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    report_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class SkillCandidateEvaluationReview(Base):
    __tablename__ = "skill_candidate_evaluation_reviews"
    __table_args__ = (
        CheckConstraint(
            "decision IN ('approved_for_release', 'changes_requested', 'rejected')",
            name="ck_candidate_evaluation_reviews_decision",
        ),
        CheckConstraint(
            "length(trim(reviewer_issuer)) > 0 AND length(trim(reviewer_subject_id)) > 0 "
            "AND length(trim(owner_issuer)) > 0 AND length(trim(owner_subject_id)) > 0 "
            "AND (reviewer_issuer <> owner_issuer OR reviewer_subject_id <> owner_subject_id)",
            name="ck_candidate_evaluation_reviews_distinct_humans",
        ),
        CheckConstraint(
            "decision = 'approved_for_release' OR length(trim(coalesce(reason, ''))) > 0",
            name="ck_candidate_evaluation_reviews_reason",
        ),
        CheckConstraint(
            "length(idempotency_key) BETWEEN 8 AND 160 "
            "AND idempotency_key = btrim(idempotency_key) "
            "AND length(request_hash) = 64 AND length(report_hash) = 64 "
            "AND length(candidate_content_hash) = 64",
            name="ck_candidate_evaluation_reviews_hashes_idempotency",
        ),
        ForeignKeyConstraint(
            ["evaluation_id", "organization_id"],
            ["skill_candidate_evaluations.id", "skill_candidate_evaluations.organization_id"],
            ondelete="CASCADE",
            name="fk_candidate_evaluation_reviews_evaluation",
        ),
        ForeignKeyConstraint(
            ["candidate_id", "organization_id"],
            ["skill_candidates.id", "skill_candidates.organization_id"],
            ondelete="CASCADE",
            name="fk_candidate_evaluation_reviews_candidate",
        ),
        ForeignKeyConstraint(
            ["revision_id", "organization_id", "candidate_id", "candidate_revision"],
            [
                "skill_candidate_revisions.id", "skill_candidate_revisions.organization_id",
                "skill_candidate_revisions.candidate_id", "skill_candidate_revisions.revision",
            ],
            ondelete="CASCADE",
            name="fk_candidate_evaluation_reviews_revision",
        ),
        ForeignKeyConstraint(
            ["report_id", "organization_id", "evaluation_id"],
            [
                "skill_candidate_evaluation_reports.id",
                "skill_candidate_evaluation_reports.organization_id",
                "skill_candidate_evaluation_reports.evaluation_id",
            ],
            ondelete="CASCADE",
            name="fk_candidate_evaluation_reviews_report",
        ),
        UniqueConstraint("evaluation_id", name="uq_candidate_evaluation_reviews_evaluation"),
        UniqueConstraint(
            "organization_id", "candidate_id", "revision_id",
            name="uq_candidate_evaluation_reviews_candidate_revision",
        ),
        UniqueConstraint(
            "organization_id", "evaluation_id", "idempotency_key",
            name="uq_candidate_evaluation_reviews_idempotency",
        ),
        Index(
            "ix_candidate_evaluation_reviews_candidate_history",
            "organization_id", "candidate_id", "created_at",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    evaluation_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    report_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    candidate_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    revision_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    candidate_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    candidate_content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    report_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    decision: Mapped[str] = mapped_column(String(32), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text)
    owner_issuer: Mapped[str] = mapped_column(String(120), nullable=False)
    owner_subject_id: Mapped[str] = mapped_column(String(200), nullable=False)
    reviewer_issuer: Mapped[str] = mapped_column(String(120), nullable=False)
    reviewer_subject_id: Mapped[str] = mapped_column(String(200), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(160), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
