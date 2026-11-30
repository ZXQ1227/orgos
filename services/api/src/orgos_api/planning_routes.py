from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from orgos_api.dependencies import get_session
from orgos_api.models import PlanProposal
from orgos_api.planner import PlannerNotConfiguredError, PlannerProviderError
from orgos_api.planning_schemas import (
    PlanApplyRead,
    PlanDecisionRequest,
    PlanGenerateRequest,
    PlanProposalRead,
    PlanReviseRequest,
)
from orgos_api.planning_service import (
    apply_approved_plan,
    create_plan_proposal,
    decide_plan,
    revise_plan_proposal,
)
from orgos_api.services import require_organization

router = APIRouter(prefix="/api/v1", tags=["goal-planning"])


@router.post(
    "/organizations/{organization_id}/goals/{goal_id}/plans",
    response_model=PlanProposalRead,
    status_code=201,
)
async def generate_plan(
    organization_id: UUID,
    goal_id: UUID,
    data: PlanGenerateRequest,
    session: AsyncSession = Depends(get_session),
) -> PlanProposal:
    try:
        return await create_plan_proposal(
            session, organization_id, goal_id, data.planning_context
        )
    except PlannerNotConfiguredError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except PlannerProviderError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get(
    "/organizations/{organization_id}/plans", response_model=list[PlanProposalRead]
)
async def list_plans(
    organization_id: UUID, session: AsyncSession = Depends(get_session)
) -> list[PlanProposal]:
    await require_organization(session, organization_id)
    result = await session.scalars(
        select(PlanProposal)
        .where(PlanProposal.organization_id == organization_id)
        .order_by(PlanProposal.created_at.desc())
    )
    return list(result.all())


@router.post(
    "/organizations/{organization_id}/plans/{proposal_id}/revise",
    response_model=PlanProposalRead,
)
async def revise_plan(
    organization_id: UUID,
    proposal_id: UUID,
    data: PlanReviseRequest,
    session: AsyncSession = Depends(get_session),
) -> PlanProposal:
    return await revise_plan_proposal(session, organization_id, proposal_id, data)


@router.post(
    "/organizations/{organization_id}/plans/{proposal_id}/decision",
    response_model=PlanProposalRead,
)
async def plan_decision(
    organization_id: UUID,
    proposal_id: UUID,
    data: PlanDecisionRequest,
    session: AsyncSession = Depends(get_session),
) -> PlanProposal:
    return await decide_plan(
        session,
        organization_id,
        proposal_id,
        data.decision,
        data.expected_content_hash,
        data.comment,
    )


@router.post(
    "/organizations/{organization_id}/plans/{proposal_id}/apply",
    response_model=PlanApplyRead,
)
async def apply_plan(
    organization_id: UUID,
    proposal_id: UUID,
    session: AsyncSession = Depends(get_session),
) -> PlanApplyRead:
    proposal, task_ids = await apply_approved_plan(session, organization_id, proposal_id)
    return PlanApplyRead(plan_id=proposal.id, status=proposal.status, task_ids=task_ids)
