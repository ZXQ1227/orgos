from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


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


class ExperienceAssessmentRead(BaseModel):
    """Read-only representation of an immutable assessment snapshot."""

    model_config = ConfigDict(from_attributes=True)
    id: UUID
    organization_id: UUID
    experience_id: UUID
    experience_version: int
    content_hash: str
    occurrence_set_hash: str
    assessment_schema_version: int
    scoring_policy_version: str
    assessment_type: str = Field(pattern="^deterministic$")
    assessment_hash: str
    score: int = Field(ge=0, le=100)
    dimension_scores_json: dict
    signals_json: dict
    evidence_snapshot_json: dict
    integrity_status: str = Field(pattern="^(verified|incomplete|failed)$")
    assessed_by_type: str = Field(pattern="^(system|human)$")
    assessed_by_id: str
    assessed_at: datetime


class SkillCandidateRevisionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    organization_id: UUID
    candidate_id: UUID
    revision: int
    schema_version: int
    proposal_json: dict
    content_hash: str = Field(pattern="^[0-9a-f]{64}$")
    created_by_issuer: str
    created_by_subject_id: str
    created_by_actor_type: str = Field(pattern="^human$")
    created_at: datetime

    @model_validator(mode="after")
    def verify_proposal_hash(self):
        from orgos_api.experience_candidate import canonical_candidate_proposal_hash

        if canonical_candidate_proposal_hash(self.proposal_json) != self.content_hash:
            raise ValueError("Candidate revision content_hash does not match proposal_json")
        return self


class SkillCandidateDecisionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    organization_id: UUID
    candidate_id: UUID
    revision_id: UUID
    expected_revision: int = Field(ge=1)
    decision_type: str = Field(
        pattern="^(submitted|approved_for_evaluation|rejected|superseded)$"
    )
    reason: str | None
    actor_issuer: str
    actor_subject_id: str
    actor_type: str = Field(pattern="^human$")
    created_at: datetime


class SkillCandidateRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    organization_id: UUID
    experience_id: UUID
    assessment_id: UUID
    source_agent_id: UUID
    owner_issuer: str
    owner_subject_id: str
    owner_actor_type: str
    source_experience_version: int = Field(ge=1)
    source_content_hash: str = Field(pattern="^[0-9a-f]{64}$")
    source_occurrence_set_hash: str = Field(pattern="^[0-9a-f]{64}$")
    source_assessment_hash: str = Field(pattern="^[0-9a-f]{64}$")
    source_assessment_schema_version: int = Field(ge=1)
    source_scoring_policy_version: str
    source_integrity_status: str = Field(pattern="^verified$")
    candidate_policy_version: str
    status: str = Field(
        pattern="^(draft|in_review|approved_for_evaluation|rejected|superseded)$"
    )
    current_revision: int = Field(ge=1)
    created_by_issuer: str
    created_by_subject_id: str
    created_by_actor_type: str = Field(pattern="^human$")
    created_at: datetime
    updated_at: datetime
