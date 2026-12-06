from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from orgos_api.dependencies import get_session
from orgos_api.dispatch_schemas import (
    CapabilityCreate,
    CapabilityRead,
    CapabilityUpdate,
    CapabilityVerifyRequest,
    DispatchDecisionRequest,
    DispatchProposalRead,
    DispatchRecommendRequest,
)
from orgos_api.dispatch_service import (
    confirm_assignment,
    create_capability,
    list_capabilities,
    latest_assignment_proposal,
    recommend_assignment,
    update_capability,
    verify_capability,
)
from orgos_api.models import AgentCapability, AssignmentProposal
from orgos_api.services import require_organization

router = APIRouter(prefix="/api/v1/organizations/{organization_id}", tags=["agent-dispatch"])


@router.post(
    "/agents/{agent_id}/capabilities",
    response_model=CapabilityRead,
    status_code=201,
)
async def register_capability(
    organization_id: UUID,
    agent_id: UUID,
    data: CapabilityCreate,
    session: AsyncSession = Depends(get_session),
) -> AgentCapability:
    await require_organization(session, organization_id)
    return await create_capability(session, organization_id, agent_id, data.model_dump())



@router.patch(
    "/agents/{agent_id}/capabilities/{capability_id}",
    response_model=CapabilityRead,
)
async def patch_capability(
    organization_id: UUID,
    agent_id: UUID,
    capability_id: UUID,
    data: CapabilityUpdate,
    session: AsyncSession = Depends(get_session),
) -> AgentCapability:
    await require_organization(session, organization_id)
    capabilities = await list_capabilities(session, organization_id, agent_id)
    if not any(item.id == capability_id for item in capabilities):
        raise HTTPException(status_code=404, detail="Capability not found")
    return await update_capability(session, organization_id, capability_id, data)


@router.post(
    "/agents/{agent_id}/capabilities/{capability_id}/verification",
    response_model=CapabilityRead,
)
async def set_capability_verification(
    organization_id: UUID,
    agent_id: UUID,
    capability_id: UUID,
    data: CapabilityVerifyRequest,
    session: AsyncSession = Depends(get_session),
) -> AgentCapability:
    await require_organization(session, organization_id)
    capabilities = await list_capabilities(session, organization_id, agent_id)
    if not any(item.id == capability_id for item in capabilities):
        raise HTTPException(status_code=404, detail="Capability not found")
    return await verify_capability(session, organization_id, capability_id, data)


@router.get(
    "/agents/{agent_id}/capabilities",
    response_model=list[CapabilityRead],
)
async def get_capabilities(
    organization_id: UUID,
    agent_id: UUID,
    session: AsyncSession = Depends(get_session),
) -> list[AgentCapability]:
    await require_organization(session, organization_id)
    return await list_capabilities(session, organization_id, agent_id)


@router.post(
    "/dispatch/recommendations",
    response_model=DispatchProposalRead,
    status_code=201,
)
async def create_recommendation(
    organization_id: UUID,
    data: DispatchRecommendRequest,
    session: AsyncSession = Depends(get_session),
) -> AssignmentProposal:
    await require_organization(session, organization_id)
    return await recommend_assignment(session, organization_id, data.task_id)


@router.get(
    "/dispatch/tasks/{task_id}/recommendation",
    response_model=DispatchProposalRead | None,
)
async def get_latest_task_recommendation(
    organization_id: UUID,
    task_id: UUID,
    session: AsyncSession = Depends(get_session),
) -> AssignmentProposal | None:
    await require_organization(session, organization_id)
    return await latest_assignment_proposal(session, organization_id, task_id)


@router.post(
    "/dispatch/recommendations/{proposal_id}/confirm",
    response_model=DispatchProposalRead,
)
async def confirm_recommendation(
    organization_id: UUID,
    proposal_id: UUID,
    data: DispatchDecisionRequest,
    session: AsyncSession = Depends(get_session),
) -> AssignmentProposal:
    await require_organization(session, organization_id)
    return await confirm_assignment(session, organization_id, proposal_id, data)
