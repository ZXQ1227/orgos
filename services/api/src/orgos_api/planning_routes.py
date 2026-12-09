from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from orgos_api.dependencies import get_session
from orgos_api.goal_synthesis_service import submit_goal_feedback
from orgos_api.models import PlanProposal
from orgos_api.planner import PlannerNotConfiguredError, PlannerProviderError
from orgos_api.planning_schemas import (
    GoalFeedbackRead,
    GoalFeedbackRequest,
    GoalLaunchRead,
    GoalLaunchRequest,
    PlanApplyRead,
    PlanApproveApplyRead,
    PlanApproveApplyRequest,
    PlanDecisionRequest,
    PlanGenerateRequest,
    PlanProposalRead,
    PlanRegenerateRequest,
    PlanReviseRequest,
)
from orgos_api.planning_service import (
    apply_approved_plan,
    approve_and_apply_plan,
    create_plan_proposal,
    decide_plan,
    get_goals_workspace,
    launch_goal_with_plan,
    regenerate_plan_proposal,
    revise_plan_proposal,
)
from orgos_api.schemas import GoalRead, TaskRead
from orgos_api.services import require_organization

router = APIRouter(prefix="/api/v1", tags=["goal-planning"])


@router.get("/organizations/{organization_id}/goals/workspace")
async def goals_workspace(
    organization_id: UUID,
    session: AsyncSession = Depends(get_session),
) -> dict:
    return await get_goals_workspace(session, organization_id)


@router.post(
    "/organizations/{organization_id}/goals/launch",
    response_model=GoalLaunchRead,
    status_code=201,
)
async def launch_goal(
    organization_id: UUID,
    data: GoalLaunchRequest,
    session: AsyncSession = Depends(get_session),
) -> GoalLaunchRead:
    goal, proposal, planner_error = await launch_goal_with_plan(session, organization_id, data)
    return GoalLaunchRead(
        goal=GoalRead.model_validate(goal),
        proposal=PlanProposalRead.model_validate(proposal) if proposal is not None else None,
        planner_error=planner_error,
    )


@router.post(
    "/organizations/{organization_id}/goals/{goal_id}/feedback",
    response_model=GoalFeedbackRead,
    status_code=201,
)
async def post_goal_feedback(
    organization_id: UUID,
    goal_id: UUID,
    data: GoalFeedbackRequest,
    session: AsyncSession = Depends(get_session),
) -> GoalFeedbackRead:
    goal, revision_task = await submit_goal_feedback(
        session, organization_id, goal_id, data.feedback
    )
    return GoalFeedbackRead(
        goal=GoalRead.model_validate(goal),
        revision_task=TaskRead.model_validate(revision_task),
    )


@router.post(
    "/organizations/{organization_id}/plans/{proposal_id}/approve-and-apply",
    response_model=PlanApproveApplyRead,
)
async def approve_and_apply_plan_route(
    organization_id: UUID,
    proposal_id: UUID,
    data: PlanApproveApplyRequest,
    session: AsyncSession = Depends(get_session),
) -> PlanApproveApplyRead:
    proposal, goal, tasks = await approve_and_apply_plan(
        session, organization_id, proposal_id, data.expected_content_hash, data.comment
    )
    return PlanApproveApplyRead(
        proposal=PlanProposalRead.model_validate(proposal),
        goal=GoalRead.model_validate(goal),
        tasks=[TaskRead.model_validate(item) for item in tasks],
    )


@router.post(
    "/organizations/{organization_id}/plans/{proposal_id}/regenerate",
    response_model=PlanProposalRead,
    status_code=201,
)
async def regenerate_plan_route(
    organization_id: UUID,
    proposal_id: UUID,
    data: PlanRegenerateRequest,
    session: AsyncSession = Depends(get_session),
) -> PlanProposal:
    try:
        return await regenerate_plan_proposal(
            session, organization_id, proposal_id, data.feedback
        )
    except PlannerNotConfiguredError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except PlannerProviderError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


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
