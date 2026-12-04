"""Persistence and governance commands for organization-scoped Candidate policies."""

from __future__ import annotations

from datetime import datetime
from hashlib import sha256
from uuid import UUID, uuid4

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from orgos_api.experience_candidate_policy import CandidateEligibilityPolicy
from orgos_api.models import (
    AuditEvent,
    SkillCandidatePolicy,
    SkillCandidatePolicyDecision,
)


class CandidatePolicyCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,79}$")
    min_occurrences: int = Field(strict=True, ge=1, le=500)
    min_score: int = Field(strict=True, ge=0, le=100)
    allowed_scoring_policy_versions: list[str] = Field(min_length=1, max_length=20)

    @model_validator(mode="after")
    def validate_scoring_policy_versions(self):
        values = self.allowed_scoring_policy_versions
        if any(not value or value.strip() != value or len(value) > 80 for value in values):
            raise ValueError("scoring policy versions must be canonical non-empty strings")
        if len(values) != len(set(values)):
            raise ValueError("scoring policy versions must be unique")
        return self


class CandidatePolicyRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    version: str
    status: str
    revision: int
    min_occurrences: int
    min_score: int
    allowed_scoring_policy_versions: list[str]
    created_by_issuer: str
    created_by_subject_id: str
    created_by_actor_type: str
    approved_by_issuer: str | None
    approved_by_subject_id: str | None
    approved_by_actor_type: str | None
    created_at: datetime
    updated_at: datetime


class CandidatePolicyDecisionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    policy_id: UUID
    policy_version: str
    policy_revision: int
    decision_type: str
    reason: str | None
    actor_issuer: str
    actor_subject_id: str
    actor_type: str
    created_at: datetime


def _require_human_actor(actor_type: str, issuer: str, subject_id: str) -> None:
    if actor_type != "human":
        raise HTTPException(403, "Candidate policy governance requires a human actor.")
    if (
        not issuer
        or not subject_id
        or issuer.strip() != issuer
        or subject_id.strip() != subject_id
    ):
        raise HTTPException(403, "Candidate policy governance requires a canonical actor identity.")


def _audit(
    organization_id: UUID,
    policy_id: UUID,
    action: str,
    actor_issuer: str,
    actor_subject_id: str,
    payload: dict,
) -> AuditEvent:
    return AuditEvent(
        organization_id=organization_id,
        actor_type="human",
        actor_id=sha256(f"{actor_issuer}\\0{actor_subject_id}".encode("utf-8")).hexdigest(),
        action=action,
        aggregate_type="skill_candidate_policy",
        aggregate_id=policy_id,
        payload=payload,
    )


async def create_candidate_policy(
    session: AsyncSession,
    organization_id: UUID,
    data: CandidatePolicyCreate,
    *,
    actor_issuer: str,
    actor_subject_id: str,
    actor_type: str,
) -> SkillCandidatePolicy:
    """Create an immutable draft policy version; it has no effect until approved."""
    _require_human_actor(actor_type, actor_issuer, actor_subject_id)
    row = SkillCandidatePolicy(
        id=uuid4(),
        organization_id=organization_id,
        version=data.version,
        status="draft",
        revision=1,
        min_occurrences=data.min_occurrences,
        min_score=data.min_score,
        allowed_scoring_policy_versions=list(data.allowed_scoring_policy_versions),
        created_by_issuer=actor_issuer,
        created_by_subject_id=actor_subject_id,
        created_by_actor_type="human",
    )
    session.add(row)
    try:
        await session.flush()
        session.add(
            _audit(
                organization_id,
                row.id,
                "skill_candidate_policy.created",
                actor_issuer,
                actor_subject_id,
                {"policy_version": row.version, "policy_revision": row.revision},
            )
        )
        await session.commit()
        await session.refresh(row)
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(409, "A policy with this organization/version already exists.") from exc
    return row


async def approve_candidate_policy(
    session: AsyncSession,
    organization_id: UUID,
    policy_id: UUID,
    expected_revision: int,
    *,
    actor_issuer: str,
    actor_subject_id: str,
    actor_type: str,
) -> SkillCandidatePolicy:
    """Approve a draft using a distinct human and an optimistic revision check."""
    _require_human_actor(actor_type, actor_issuer, actor_subject_id)
    row = await session.scalar(
        select(SkillCandidatePolicy)
        .where(
            SkillCandidatePolicy.id == policy_id,
            SkillCandidatePolicy.organization_id == organization_id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if row is None:
        raise HTTPException(404, "Candidate policy not found.")
    if row.revision != expected_revision:
        raise HTTPException(409, "Candidate policy revision is stale.")
    if row.status != "draft":
        raise HTTPException(409, "Only draft Candidate policies can be approved.")
    if (row.created_by_issuer, row.created_by_subject_id) == (actor_issuer, actor_subject_id):
        raise HTTPException(403, "A policy author cannot approve their own policy.")

    row.status = "approved"
    row.revision += 1
    row.approved_by_issuer = actor_issuer
    row.approved_by_subject_id = actor_subject_id
    row.approved_by_actor_type = "human"
    session.add(
        SkillCandidatePolicyDecision(
            organization_id=organization_id,
            policy_id=row.id,
            policy_version=row.version,
            policy_revision=row.revision,
            decision_type="approved",
            reason=None,
            actor_issuer=actor_issuer,
            actor_subject_id=actor_subject_id,
            actor_type="human",
        )
    )
    session.add(
        _audit(
            organization_id,
            row.id,
            "skill_candidate_policy.approved",
            actor_issuer,
            actor_subject_id,
            {"policy_version": row.version, "policy_revision": row.revision},
        )
    )
    await session.commit()
    await session.refresh(row)
    return row


async def disable_candidate_policy(
    session: AsyncSession,
    organization_id: UUID,
    policy_id: UUID,
    expected_revision: int,
    reason: str,
    *,
    actor_issuer: str,
    actor_subject_id: str,
    actor_type: str,
) -> SkillCandidatePolicy:
    """Disable an approved policy without rewriting its immutable definition."""
    _require_human_actor(actor_type, actor_issuer, actor_subject_id)
    if not reason.strip() or len(reason) > 2000:
        raise HTTPException(422, "Disabling a policy requires a bounded non-empty reason.")
    row = await session.scalar(
        select(SkillCandidatePolicy)
        .where(
            SkillCandidatePolicy.id == policy_id,
            SkillCandidatePolicy.organization_id == organization_id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if row is None:
        raise HTTPException(404, "Candidate policy not found.")
    if row.revision != expected_revision:
        raise HTTPException(409, "Candidate policy revision is stale.")
    if row.status != "approved":
        raise HTTPException(409, "Only approved Candidate policies can be disabled.")

    row.status = "disabled"
    row.revision += 1
    session.add(
        SkillCandidatePolicyDecision(
            organization_id=organization_id,
            policy_id=row.id,
            policy_version=row.version,
            policy_revision=row.revision,
            decision_type="disabled",
            reason=reason.strip(),
            actor_issuer=actor_issuer,
            actor_subject_id=actor_subject_id,
            actor_type="human",
        )
    )
    session.add(
        _audit(
            organization_id,
            row.id,
            "skill_candidate_policy.disabled",
            actor_issuer,
            actor_subject_id,
            {
                "policy_version": row.version,
                "policy_revision": row.revision,
                "reason_code": "human_disabled",
            },
        )
    )
    await session.commit()
    await session.refresh(row)
    return row


async def get_approved_candidate_policy(
    session: AsyncSession, organization_id: UUID, version: str
) -> CandidateEligibilityPolicy | None:
    """Resolve an explicitly named approved policy; never choose an implicit default."""
    row = await session.scalar(
        select(SkillCandidatePolicy)
        .where(
            SkillCandidatePolicy.organization_id == organization_id,
            SkillCandidatePolicy.version == version,
            SkillCandidatePolicy.status == "approved",
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if row is None:
        return None
    return CandidateEligibilityPolicy.model_validate(
        {
            "organization_id": row.organization_id,
            "version": row.version,
            "status": row.status,
            "min_occurrences": row.min_occurrences,
            "min_score": row.min_score,
            "allowed_scoring_policy_versions": row.allowed_scoring_policy_versions,
            "created_by_issuer": row.created_by_issuer,
            "created_by_subject_id": row.created_by_subject_id,
            "created_by_actor_type": row.created_by_actor_type,
            "approved_by_issuer": row.approved_by_issuer,
            "approved_by_subject_id": row.approved_by_subject_id,
            "approved_by_actor_type": row.approved_by_actor_type,
        }
    )
