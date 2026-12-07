from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class MemoryContent(BaseModel):
    """Bounded semantic fields only; raw prompts and tool payloads are not accepted."""

    model_config = ConfigDict(extra="forbid")

    facts: list[str] = Field(default_factory=list, max_length=30)
    preferences: list[str] = Field(default_factory=list, max_length=20)
    constraints: list[str] = Field(default_factory=list, max_length=20)
    tags: list[str] = Field(default_factory=list, max_length=30)

    @model_validator(mode="after")
    def validate_bounded_text(self):
        for name in ("facts", "preferences", "constraints", "tags"):
            values = getattr(self, name)
            if any(not value.strip() or len(value) > 1000 for value in values):
                raise ValueError(f"{name} entries must be non-empty and <= 1000 characters")
        return self


class MemoryEvidenceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_type: Literal["experience", "agent_run"]
    source_id: str = Field(min_length=1, max_length=200)
    source_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


class MemoryCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scope: Literal["agent_private", "user_private", "org_shared", "task_session"]
    owner_agent_id: UUID
    task_id: UUID | None = None
    memory_type: str = Field(pattern=r"^[a-z][a-z0-9_.-]{1,39}$")
    title: str = Field(min_length=1, max_length=240)
    summary: str = Field(min_length=1, max_length=4000)
    content: MemoryContent
    expires_at: datetime | None = None
    evidence: list[MemoryEvidenceInput] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def validate_scope_shape(self):
        if self.scope == "task_session" and (self.task_id is None or self.expires_at is None):
            raise ValueError("task_session Memory requires task_id and expires_at")
        if self.scope != "task_session" and self.task_id is not None:
            raise ValueError("task_id is only valid for task_session Memory")
        if self.expires_at is not None and self.expires_at.utcoffset() is None:
            raise ValueError("expires_at must include a timezone.")
        return self


class MemoryEvidenceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    source_type: str
    source_id: str
    source_hash: str
    created_at: datetime


class MemoryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    scope: str
    owner_agent_id: UUID | None
    task_id: UUID | None
    memory_type: str
    title: str
    summary: str
    content_json: dict
    content_hash: str
    status: str
    version: int
    expires_at: datetime | None
    deleted_at: datetime | None = None
    deleted_by_type: str | None = None
    deleted_by_id: str | None = None
    deletion_reason: str | None = None
    created_at: datetime
    updated_at: datetime
    relevance_score: float | None = None
    evidence: list[MemoryEvidenceRead] = Field(default_factory=list)


class MemoryGrantCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    grantee_agent_id: UUID | None = None
    grantee_issuer: str | None = Field(default=None, min_length=1, max_length=120)
    grantee_subject_id: str | None = Field(default=None, min_length=1, max_length=200)
    expires_at: datetime | None = None

    @model_validator(mode="after")
    def validate_single_grantee(self):
        agent_target = self.grantee_agent_id is not None
        any_identity = self.grantee_issuer is not None or self.grantee_subject_id is not None
        identity_target = self.grantee_issuer is not None and self.grantee_subject_id is not None
        if not ((agent_target and not any_identity) or (not agent_target and identity_target)):
            raise ValueError("Provide exactly one Agent or human-principal grantee")
        if self.expires_at is not None and self.expires_at.utcoffset() is None:
            raise ValueError("expires_at must include a timezone.")
        return self


class MemoryLifecycleMutation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=1)
    reason: str = Field(min_length=1, max_length=2000)


class MemorySearchResponse(BaseModel):
    items: list[MemoryRead]
    total: int
    authorization_filter_applied_before_ranking: Literal[True] = True

class ExperienceOwnerBindingCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_agent_id: UUID
    confirm_ownership: Literal[True]


class ExperienceOwnerBindingRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    owner_issuer: str
    owner_subject_id: str
    user_agent_id: UUID
    status: str
    adopt_legacy_experiences: bool
    version: int
    created_at: datetime
    updated_at: datetime


class MemoryGrantRevoke(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=1, max_length=2000)


class ExperienceOwnerBindingRevoke(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=1)
    reason: str = Field(min_length=1, max_length=2000)
