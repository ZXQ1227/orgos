from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ExperienceExtractionCreate(BaseModel):
    idempotency_key: str = Field(min_length=8, max_length=160)


class ExperienceExtractionJobRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    organization_id: UUID
    source_run_id: UUID
    source_agent_id: UUID
    status: str
    attempt_count: int
    max_attempts: int
    error_code: str | None
    created_at: datetime
    completed_at: datetime | None


class ExperienceDecision(BaseModel):
    decision: str = Field(pattern="^(accept|reject)$")
    reason: str | None = Field(default=None, max_length=2000)
    expected_version: int = Field(ge=1)


class ExperienceEvidenceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    occurrence_id: UUID
    source_type: str
    source_id: UUID
    source_event_type: str | None
    source_hash: str
    created_at: datetime


class ExperienceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    organization_id: UUID
    source_run_id: UUID
    source_agent_id: UUID
    experience_type: str
    title: str
    summary: str
    details_json: dict
    confidence: float
    status: str
    fingerprint: str
    content_hash: str
    extractor_version: str
    version: int
    created_at: datetime
    updated_at: datetime
    evidence: list[ExperienceEvidenceRead] = Field(default_factory=list)


class ExperienceArchive(BaseModel):
    reason: str = Field(min_length=1, max_length=2000)
    expected_version: int = Field(ge=1)
