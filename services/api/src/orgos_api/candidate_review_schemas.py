from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class CandidateEvaluationReportRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    evaluation_id: UUID
    candidate_id: UUID
    revision_id: UUID
    candidate_revision: int
    candidate_content_hash: str
    evaluation_result_hash: str
    report_schema_version: int
    report_json: dict
    report_hash: str
    created_at: datetime


class CandidateEvaluationReviewCreate(BaseModel):
    decision: Literal["approved_for_release", "changes_requested", "rejected"]
    reason: str | None = Field(default=None, max_length=4000)
    expected_revision: int = Field(ge=1)
    expected_report_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    idempotency_key: str = Field(min_length=8, max_length=160)

    @field_validator("idempotency_key")
    @classmethod
    def canonical_key(cls, value: str) -> str:
        if value.strip() != value:
            raise ValueError("Idempotency key must not contain surrounding whitespace.")
        return value

    @field_validator("reason")
    @classmethod
    def normalize_reason(cls, value: str | None) -> str | None:
        return value.strip() if value is not None else None


class CandidateEvaluationReviewRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    evaluation_id: UUID
    report_id: UUID
    candidate_id: UUID
    revision_id: UUID
    candidate_revision: int
    candidate_content_hash: str
    report_hash: str
    decision: str
    reason: str | None
    reviewer_issuer: str
    reviewer_subject_id: str
    created_at: datetime
