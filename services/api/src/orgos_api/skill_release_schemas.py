"""Schemas for provenance-verified Skill Release creation and reads."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class SkillReleaseCreate(BaseModel):
    evaluation_id: UUID
    expected_report_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    idempotency_key: str = Field(min_length=8, max_length=160)
    release_notes: str | None = Field(default=None, max_length=4000)

    @field_validator("idempotency_key")
    @classmethod
    def canonical_idempotency_key(cls, value: str) -> str:
        if value.strip() != value:
            raise ValueError("Idempotency key must not contain surrounding whitespace.")
        return value

    @field_validator("release_notes")
    @classmethod
    def canonical_release_notes(cls, value: str | None) -> str | None:
        if value is not None and value.strip() != value:
            raise ValueError("Release notes must not contain surrounding whitespace.")
        return value


class SkillReleaseRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    candidate_id: UUID
    revision_id: UUID
    candidate_revision: int
    evaluation_id: UUID
    report_id: UUID
    review_id: UUID
    source_agent_id: UUID
    skill_code: str
    release_version: int
    candidate_content_hash: str
    evaluation_result_hash: str
    report_hash: str
    release_schema_version: int
    release_payload: dict
    release_hash: str
    release_notes: str | None
    created_by_issuer: str
    created_by_subject_id: str
    created_at: datetime
