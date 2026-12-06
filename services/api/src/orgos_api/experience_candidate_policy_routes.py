"""Organization-scoped Candidate Eligibility Policy administration routes."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from orgos_api.api_authorization import current_actor_context
from orgos_api.dependencies import get_session
from orgos_api.experience_candidate_policy_registry import (
    CandidatePolicyCreate,
    CandidatePolicyDecisionRead,
    CandidatePolicyRead,
    approve_candidate_policy,
    create_candidate_policy,
    disable_candidate_policy,
)
from orgos_api.models import SkillCandidatePolicy, SkillCandidatePolicyDecision
from orgos_api.services import require_organization

router = APIRouter(tags=["capability-evolution"])


class CandidatePolicyApprove(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_revision: int = Field(strict=True, ge=1)


class CandidatePolicyDisable(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_revision: int = Field(strict=True, ge=1)
    reason: str = Field(min_length=1, max_length=2000)


def _actor_kwargs() -> dict[str, str]:
    actor = current_actor_context.get() or {}
    return {
        "actor_issuer": actor.get("iss", "orgos"),
        "actor_subject_id": actor.get("sub", ""),
        "actor_type": actor.get("actor_type", "human"),
    }


@router.post(
    "/api/v1/organizations/{organization_id}/candidate-policies",
    response_model=CandidatePolicyRead,
    status_code=201,
)
async def post_candidate_policy(
    organization_id: UUID,
    data: CandidatePolicyCreate,
    session: AsyncSession = Depends(get_session),
):
    await require_organization(session, organization_id)
    return await create_candidate_policy(
        session, organization_id, data, **_actor_kwargs()
    )


@router.get(
    "/api/v1/organizations/{organization_id}/candidate-policies",
    response_model=list[CandidatePolicyRead],
)
async def get_candidate_policies(
    organization_id: UUID,
    status: str | None = Query(default=None, pattern="^(draft|approved|disabled)$"),
    limit: int = Query(default=50, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
):
    await require_organization(session, organization_id)
    statement = select(SkillCandidatePolicy).where(
        SkillCandidatePolicy.organization_id == organization_id
    )
    if status is not None:
        statement = statement.where(SkillCandidatePolicy.status == status)
    rows = await session.scalars(
        statement.order_by(
            SkillCandidatePolicy.created_at.desc(), SkillCandidatePolicy.id.desc()
        ).limit(limit)
    )
    return list(rows.all())


@router.get(
    "/api/v1/organizations/{organization_id}/candidate-policies/{policy_id}",
    response_model=CandidatePolicyRead,
)
async def get_candidate_policy(
    organization_id: UUID,
    policy_id: UUID,
    session: AsyncSession = Depends(get_session),
):
    await require_organization(session, organization_id)
    row = await session.scalar(
        select(SkillCandidatePolicy).where(
            SkillCandidatePolicy.id == policy_id,
            SkillCandidatePolicy.organization_id == organization_id,
        )
    )
    if row is None:
        raise HTTPException(404, "Candidate policy not found.")
    return row


@router.post(
    "/api/v1/organizations/{organization_id}/candidate-policies/{policy_id}/approval",
    response_model=CandidatePolicyRead,
)
async def post_candidate_policy_approval(
    organization_id: UUID,
    policy_id: UUID,
    data: CandidatePolicyApprove,
    session: AsyncSession = Depends(get_session),
):
    await require_organization(session, organization_id)
    return await approve_candidate_policy(
        session,
        organization_id,
        policy_id,
        data.expected_revision,
        **_actor_kwargs(),
    )


@router.post(
    "/api/v1/organizations/{organization_id}/candidate-policies/{policy_id}/disable",
    response_model=CandidatePolicyRead,
)
async def post_candidate_policy_disable(
    organization_id: UUID,
    policy_id: UUID,
    data: CandidatePolicyDisable,
    session: AsyncSession = Depends(get_session),
):
    await require_organization(session, organization_id)
    return await disable_candidate_policy(
        session,
        organization_id,
        policy_id,
        data.expected_revision,
        data.reason,
        **_actor_kwargs(),
    )


@router.get(
    "/api/v1/organizations/{organization_id}/candidate-policies/{policy_id}/decisions",
    response_model=list[CandidatePolicyDecisionRead],
)
async def get_candidate_policy_decisions(
    organization_id: UUID,
    policy_id: UUID,
    limit: int = Query(default=50, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
):
    await require_organization(session, organization_id)
    policy_exists = await session.scalar(
        select(SkillCandidatePolicy.id).where(
            SkillCandidatePolicy.id == policy_id,
            SkillCandidatePolicy.organization_id == organization_id,
        )
    )
    if policy_exists is None:
        raise HTTPException(404, "Candidate policy not found.")
    rows = await session.scalars(
        select(SkillCandidatePolicyDecision)
        .where(
            SkillCandidatePolicyDecision.organization_id == organization_id,
            SkillCandidatePolicyDecision.policy_id == policy_id,
        )
        .order_by(
            SkillCandidatePolicyDecision.policy_revision.desc(),
            SkillCandidatePolicyDecision.created_at.desc(),
        )
        .limit(limit)
    )
    return list(rows.all())
