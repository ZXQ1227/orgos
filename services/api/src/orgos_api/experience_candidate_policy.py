"""Versioned, fail-closed eligibility policy for Skill Candidate creation.

This module evaluates eligibility only. It never creates Candidates, grants tools,
changes Agent configuration, or interprets a proposal as executable capability.
"""
from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class CandidateEligibilityPolicy(BaseModel):
    """An explicitly approved policy snapshot; no implicit thresholds are provided."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    organization_id: UUID
    version: str = Field(min_length=1, max_length=80)
    status: Literal["draft", "approved", "disabled"]
    min_occurrences: int = Field(strict=True, ge=1, le=500)
    min_score: int = Field(strict=True, ge=0, le=100)
    allowed_scoring_policy_versions: tuple[str, ...] = Field(min_length=1, max_length=20)
    created_by_issuer: str = Field(min_length=1, max_length=120)
    created_by_subject_id: str = Field(min_length=1, max_length=200)
    created_by_actor_type: Literal["human"] = "human"
    approved_by_issuer: str | None = Field(default=None, max_length=120)
    approved_by_subject_id: str | None = Field(default=None, max_length=200)
    approved_by_actor_type: Literal["human"] | None = None

    @model_validator(mode="after")
    def validate_policy_governance(self):
        if any(
            not value or value.strip() != value
            for value in self.allowed_scoring_policy_versions
        ):
            raise ValueError("scoring policy versions must be canonical non-empty strings")
        if len(set(self.allowed_scoring_policy_versions)) != len(
            self.allowed_scoring_policy_versions
        ):
            raise ValueError("scoring policy versions must be unique")
        if self.status == "approved":
            if (
                not self.approved_by_issuer
                or not self.approved_by_subject_id
                or self.approved_by_actor_type != "human"
            ):
                raise ValueError("approved policy requires a human approver identity")
            if (
                self.created_by_issuer == self.approved_by_issuer
                and self.created_by_subject_id == self.approved_by_subject_id
            ):
                raise ValueError("policy author cannot approve their own policy")
        elif any(
            value is not None
            for value in (
                self.approved_by_issuer,
                self.approved_by_subject_id,
                self.approved_by_actor_type,
            )
        ):
            raise ValueError("only approved policies may carry an approver identity")
        return self


class CandidateEligibilityDecision(BaseModel):
    """Stable machine-readable decision; reason codes are safe to audit and expose."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    eligible: bool
    policy_version: str | None
    reason_codes: tuple[str, ...]


def _is_sha256(value: object) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(character in "0123456789abcdef" for character in value)
    )


def evaluate_candidate_eligibility(
    policy: CandidateEligibilityPolicy | None,
    *,
    organization_id: UUID,
    owner_issuer: str,
    owner_subject_id: str,
    owner_actor_type: str,
    actor_issuer: str,
    actor_subject_id: str,
    actor_type: str,
    experience_status: str,
    experience_version: int,
    experience_content_hash: str,
    assessment_organization_id: UUID,
    assessment_experience_version: int,
    assessment_content_hash: str,
    assessment_hash: str,
    assessment_occurrence_set_hash: str,
    current_occurrence_set_hash: str,
    occurrence_count: int,
    assessment_score: int,
    assessment_integrity_status: str,
    assessment_type: str,
    scoring_policy_version: str,
) -> CandidateEligibilityDecision:
    """Evaluate a freshly loaded, transaction-locked snapshot without side effects."""
    reasons: list[str] = []
    if policy is None:
        return CandidateEligibilityDecision(
            eligible=False,
            policy_version=None,
            reason_codes=("candidate_policy_unconfigured",),
        )
    if policy.status != "approved":
        reasons.append("candidate_policy_not_approved")
    if policy.organization_id != organization_id:
        reasons.append("candidate_policy_scope_mismatch")
    if owner_actor_type != "human" or actor_type != "human":
        reasons.append("human_owner_and_actor_required")
    if (owner_issuer, owner_subject_id) != (actor_issuer, actor_subject_id):
        reasons.append("candidate_owner_mismatch")
    if experience_status != "accepted":
        reasons.append("experience_not_accepted")
    if (
        isinstance(experience_version, bool)
        or not isinstance(experience_version, int)
        or experience_version < 1
        or assessment_experience_version != experience_version
    ):
        reasons.append("assessment_experience_version_stale")
    if (
        not _is_sha256(experience_content_hash)
        or not _is_sha256(assessment_content_hash)
        or assessment_content_hash != experience_content_hash
    ):
        reasons.append("assessment_content_hash_stale")
    if not _is_sha256(assessment_hash):
        reasons.append("assessment_hash_invalid")
    if (
        not _is_sha256(current_occurrence_set_hash)
        or not _is_sha256(assessment_occurrence_set_hash)
        or assessment_occurrence_set_hash != current_occurrence_set_hash
    ):
        reasons.append("assessment_occurrence_set_stale")
    if assessment_organization_id != organization_id:
        reasons.append("assessment_organization_mismatch")
    if assessment_integrity_status != "verified":
        reasons.append("assessment_integrity_not_verified")
    if assessment_type != "deterministic":
        reasons.append("assessment_type_unsupported")
    if (
        isinstance(occurrence_count, bool)
        or not isinstance(occurrence_count, int)
        or not 1 <= occurrence_count <= 500
        or occurrence_count < policy.min_occurrences
    ):
        reasons.append("candidate_recurrence_below_policy")
    if (
        isinstance(assessment_score, bool)
        or not isinstance(assessment_score, int)
        or not 0 <= assessment_score <= 100
        or assessment_score < policy.min_score
    ):
        reasons.append("candidate_quality_below_policy")
    if scoring_policy_version not in policy.allowed_scoring_policy_versions:
        reasons.append("assessment_scoring_policy_not_allowed")
    return CandidateEligibilityDecision(
        eligible=not reasons,
        policy_version=policy.version,
        reason_codes=tuple(reasons),
    )
