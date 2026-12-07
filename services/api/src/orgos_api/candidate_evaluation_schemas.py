from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class CandidateEvaluationCreate(BaseModel):
    idempotency_key: str = Field(min_length=8, max_length=160)
    expected_revision: int = Field(ge=1)


class CandidateEvaluationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    candidate_id: UUID
    revision_id: UUID
    candidate_revision: int
    candidate_content_hash: str
    suite_version: str
    suite_hash: str
    fixture_set_hash: str
    status: str
    attempt_count: int
    max_attempts: int
    result_json: dict | None
    result_hash: str | None
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None


class CandidateEvaluationCheckRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    check_key: str
    status: str
    diagnostic_code: str
    input_hash: str
    output_hash: str
    created_at: datetime


class CandidateEvaluationDetail(CandidateEvaluationRead):
    checks: list[CandidateEvaluationCheckRead]
