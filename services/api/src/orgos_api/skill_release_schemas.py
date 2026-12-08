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
    lifecycle_state: Literal["prepared", "published", "deprecated", "revoked"] = "prepared"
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


class SkillReleaseGrantCreate(BaseModel):
    permission: Literal["publish_skill_release", "manage_skill_release_lifecycle", "revoke_skill_release"]
    grantee_issuer: Literal["orgos"] = "orgos"
    grantee_subject_id: str = Field(min_length=1, max_length=200)
    idempotency_key: str = Field(min_length=8, max_length=160)

    @field_validator("grantee_issuer", "grantee_subject_id", "idempotency_key")
    @classmethod
    def nonblank_trimmed(cls, value: str) -> str:
        if value.strip() != value or not value.strip():
            raise ValueError("Value must be non-empty and have no surrounding whitespace.")
        return value


class SkillReleaseGrantRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    release_id: UUID
    permission: str
    grantee_issuer: str
    grantee_subject_id: str
    granted_by_issuer: str
    granted_by_subject_id: str
    status: Literal["active", "revoked"]
    created_at: datetime
    revoked_at: datetime | None
    revoked_by_issuer: str | None
    revoked_by_subject_id: str | None


class SkillReleaseApprovalCreate(BaseModel):
    action: Literal["publish"] = "publish"
    channel: str = Field(
        default="stable", min_length=1, max_length=40,
        pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._-]*$",
    )
    expected_channel_version: int = Field(ge=0)
    reason: str | None = Field(default=None, max_length=2000)
    expires_in_seconds: int = Field(default=900, ge=60, le=3600)
    idempotency_key: str = Field(min_length=8, max_length=160)

    @field_validator("channel")
    @classmethod
    def _reject_reserved_channel(cls, value: str) -> str:
        if value.lower() == "all":
            raise ValueError("Channel name 'all' is reserved for Release-wide lifecycle events.")
        return value

    @field_validator("idempotency_key")
    @classmethod
    def _canonical_key(cls, value: str) -> str:
        if value.strip() != value or not value.strip():
            raise ValueError("idempotency_key must not contain leading/trailing whitespace.")
        return value


class SkillReleaseApprovalRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    release_id: UUID
    release_hash: str
    action: str
    channel: str
    expected_channel_version: int
    target_release_id: UUID | None
    reason: str | None
    approver_issuer: str
    approver_subject_id: str
    created_at: datetime
    expires_at: datetime
    consumed_at: datetime | None
    consumed_by_issuer: str | None
    consumed_by_subject_id: str | None
    invalidated_at: datetime | None
    invalidated_by_issuer: str | None
    invalidated_by_subject_id: str | None
    invalidation_reason: str | None
    idempotency_key: str


class SkillReleasePublish(BaseModel):
    approval_id: UUID
    expected_channel_version: int = Field(ge=0)
    idempotency_key: str = Field(min_length=8, max_length=160)

    @field_validator("idempotency_key")
    @classmethod
    def _canonical_key(cls, value: str) -> str:
        if value.strip() != value or not value.strip():
            raise ValueError("idempotency_key must not contain leading/trailing whitespace.")
        return value


class SkillReleaseChannelRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    skill_id: UUID
    channel: str
    current_release_id: UUID | None
    version: int
    updated_at: datetime
    current_release_lifecycle_state: Literal["prepared", "published", "deprecated", "revoked"] | None = None


class SkillReleasePublishResult(BaseModel):
    event_id: UUID
    release_id: UUID
    release_hash: str
    event_type: Literal["published"]
    channel: SkillReleaseChannelRead
    approval_id: UUID


class SkillReleaseLifecycleEventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    skill_id: UUID
    release_id: UUID
    event_type: Literal["publication_approved", "published", "deprecated", "revoked", "rollback"]
    from_state: str | None
    to_state: str
    release_hash: str
    previous_release_id: UUID | None
    replacement_release_id: UUID | None
    channel: str
    expected_channel_version: int
    resulting_channel_version: int
    actor_issuer: str
    actor_subject_hash: str
    reason: str | None
    approval_id: UUID | None
    idempotency_key: str
    request_hash: str
    created_at: datetime


class SkillReleaseLifecycleCommand(BaseModel):
    expected_state: Literal["prepared", "published", "deprecated"]
    reason: str = Field(min_length=1, max_length=2000)
    idempotency_key: str = Field(min_length=8, max_length=160)

    @field_validator("reason", "idempotency_key")
    @classmethod
    def canonical_text(cls, value: str) -> str:
        if value.strip() != value or not value.strip():
            raise ValueError("Value must be non-empty and have no surrounding whitespace.")
        return value


class SkillReleaseLifecycleCommandResult(BaseModel):
    event_id: UUID
    release_id: UUID
    lifecycle_state: Literal["deprecated", "revoked"]
    affected_channels: list[str]
