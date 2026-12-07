from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class SkillReleasePrepare(BaseModel):
    expected_revision: int = Field(ge=1)
    expected_report_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    idempotency_key: str = Field(min_length=8, max_length=160)

    @field_validator("idempotency_key")
    @classmethod
    def canonical_key(cls, value: str) -> str:
        if value.strip() != value:
            raise ValueError("Idempotency key must not contain surrounding whitespace.")
        return value


class SkillReleaseRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    skill_id: UUID
    candidate_id: UUID
    revision_id: UUID
    candidate_revision: int
    evaluation_id: UUID
    report_id: UUID
    review_id: UUID
    release_version: str
    status: Literal["prepared", "published", "deprecated", "revoked"]
    manifest_schema_version: int
    manifest_json: dict
    manifest_hash: str
    package_hash: str
    attestation_json: dict
    attestation_hash: str
    package_size: int
    candidate_content_hash: str
    evaluation_result_hash: str
    report_hash: str
    prepared_by_issuer: str
    prepared_by_subject_id: str
    created_at: datetime
