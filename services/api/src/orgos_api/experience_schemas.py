from datetime import datetime
from typing import Literal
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

    @model_validator(mode="after")
    def require_rejection_reason(self):
        if self.decision == "reject" and not (self.reason or "").strip():
            raise ValueError("A rejection reason is required.")
        return self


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


class SkillCandidateProposalStep(BaseModel):
    """Inert declarative step; it cannot carry tool arguments or executable code."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["instruction", "condition", "tool_reference", "human_review", "output"]
    description: str = Field(min_length=1, max_length=2000)
    tool_code: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9_.:-]{1,100}$")

    @model_validator(mode="after")
    def validate_tool_reference(self):
        if self.kind == "tool_reference" and self.tool_code is None:
            raise ValueError("tool_reference steps require a tool_code reference")
        if self.kind != "tool_reference" and self.tool_code is not None:
            raise ValueError("tool_code is only valid for tool_reference steps")
        return self


class SkillCandidateDataField(BaseModel):
    """A bounded data field declaration, never an executable schema fragment."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    data_type: Literal["string", "integer", "number", "boolean", "object", "array"]
    required: bool = True
    description: str = Field(min_length=1, max_length=500)
    enum_values: list[str | int | float | bool] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def validate_enum_values(self):
        if self.enum_values and self.data_type not in {"string", "integer", "number", "boolean"}:
            raise ValueError("enum_values are only supported for scalar field types")
        if len({str(value) for value in self.enum_values}) != len(self.enum_values):
            raise ValueError("enum_values must be unique")
        return self


class SkillCandidateOutputSchema(BaseModel):
    """Explicit output contract with no arbitrary JSON Schema keywords."""

    model_config = ConfigDict(extra="forbid")

    format: Literal["json", "text", "markdown"] = "json"
    fields: list[SkillCandidateDataField] = Field(default_factory=list, max_length=30)

    @model_validator(mode="after")
    def validate_output_fields(self):
        names = [field.name for field in self.fields]
        if len(names) != len(set(names)):
            raise ValueError("output field names must be unique")
        if self.format == "json" and not self.fields:
            raise ValueError("JSON output requires at least one declared field")
        if self.format != "json" and self.fields:
            raise ValueError("text and markdown outputs cannot declare JSON fields")
        return self


class SkillCandidateProposal(BaseModel):
    """Bounded, non-executable proposal payload stored as a canonical revision."""

    model_config = ConfigDict(extra="forbid")

    display_name: str = Field(min_length=1, max_length=120)
    purpose: str = Field(min_length=1, max_length=2000)
    trigger_conditions: list[str] = Field(min_length=1, max_length=20)
    required_inputs: list[SkillCandidateDataField] = Field(default_factory=list, max_length=30)
    steps: list[SkillCandidateProposalStep] = Field(min_length=1, max_length=50)
    allowed_tool_codes: list[str] = Field(default_factory=list, max_length=20)
    expected_output: SkillCandidateOutputSchema
    failure_modes: list[str] = Field(default_factory=list, max_length=20)
    stop_conditions: list[str] = Field(default_factory=list, max_length=20)
    escalation_conditions: list[str] = Field(default_factory=list, max_length=20)
    limitations: list[str] = Field(default_factory=list, max_length=20)
    excluded_scenarios: list[str] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def validate_bounded_inert_payload(self):
        from orgos_api.experience_candidate import canonical_candidate_proposal_json

        if len(set(self.allowed_tool_codes)) != len(self.allowed_tool_codes):
            raise ValueError("allowed_tool_codes must be unique")
        if any(
            not code
            or len(code) > 100
            or not code.isascii()
            or any(not (char.isalnum() or char in "_.:-") for char in code)
            for code in self.allowed_tool_codes
        ):
            raise ValueError("allowed_tool_codes must use the canonical tool-code format")
        input_names = [field.name for field in self.required_inputs]
        if len(input_names) != len(set(input_names)):
            raise ValueError("required input field names must be unique")
        referenced = {
            step.tool_code for step in self.steps if step.kind == "tool_reference"
        }
        if not referenced <= set(self.allowed_tool_codes):
            raise ValueError("tool_reference steps must reference an allowed_tool_code")
        for field_name in (
            "trigger_conditions", "failure_modes", "stop_conditions",
            "escalation_conditions", "limitations", "excluded_scenarios",
        ):
            values = getattr(self, field_name)
            if any(not value or value.strip() != value or len(value) > 1000 for value in values):
                raise ValueError(f"{field_name} entries must be bounded canonical text")
        serialized = canonical_candidate_proposal_json(self.model_dump(mode="json"))
        if len(serialized.encode("utf-8")) > 65536:
            raise ValueError("Candidate proposal exceeds the 64 KiB limit")
        return self


class SkillCandidateCreate(BaseModel):
    """Explicit human request to derive a non-executable Candidate from an Assessment."""

    model_config = ConfigDict(extra="forbid")

    assessment_id: UUID
    candidate_policy_version: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,79}$")
    idempotency_key: str = Field(min_length=8, max_length=160)
    proposal: SkillCandidateProposal

    @model_validator(mode="after")
    def validate_idempotency_key(self):
        if self.idempotency_key.strip() != self.idempotency_key:
            raise ValueError("idempotency_key must be canonical without surrounding whitespace")
        return self




class SkillCandidateCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_revision: int = Field(strict=True, ge=1)
    idempotency_key: str = Field(min_length=8, max_length=160)
    reason: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def validate_command(self):
        if self.idempotency_key.strip() != self.idempotency_key:
            raise ValueError("idempotency_key must be canonical without surrounding whitespace")
        if self.reason is not None and self.reason.strip() != self.reason:
            raise ValueError("reason must be canonical without surrounding whitespace")
        return self


class SkillCandidateRevise(SkillCandidateCommand):
    proposal: SkillCandidateProposal


class SkillCandidateReview(SkillCandidateCommand):
    decision: Literal["approve_for_evaluation", "reject"]

    @model_validator(mode="after")
    def require_rejection_reason(self):
        if self.decision == "reject" and not (self.reason or "").strip():
            raise ValueError("A rejection reason is required.")
        return self


class SkillCandidateReviewGrantCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reviewer_issuer: str = Field(min_length=1, max_length=120)
    reviewer_subject_id: str = Field(min_length=1, max_length=200)

    @model_validator(mode="after")
    def validate_reviewer(self):
        if (
            self.reviewer_issuer.strip() != self.reviewer_issuer
            or self.reviewer_subject_id.strip() != self.reviewer_subject_id
        ):
            raise ValueError("Reviewer identity must be canonical.")
        return self


class SkillCandidateReviewGrantRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    reviewer_issuer: str
    reviewer_subject_id: str
    status: Literal["active", "revoked"]
    created_at: datetime
    revoked_at: datetime | None


class SkillCandidateSupersede(SkillCandidateCommand):
    successor_candidate_id: UUID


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
        pattern="^(submitted|revised|approved_for_evaluation|rejected|superseded|withdrawn)$"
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
        pattern="^(draft|in_review|approved_for_evaluation|rejected|superseded|withdrawn)$"
    )
    current_revision: int = Field(ge=1)
    created_by_issuer: str
    created_by_subject_id: str
    created_by_actor_type: str = Field(pattern="^human$")
    created_at: datetime
    updated_at: datetime
