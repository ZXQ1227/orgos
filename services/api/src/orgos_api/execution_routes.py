from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from orgos_api.api_authorization import require_current_agent_scope
from orgos_api.dependencies import get_session
from orgos_api.execution_schemas import (
    DeliverableRead,
    ExecutionApprovalRequest,
    ExecutionCancelRequest,
    ExecutionEventRead,
    ExecutionRunCreate,
    ExecutionRunRead,
)
from orgos_api.execution_service import (
    approve_run,
    create_run,
    list_runs,
    revoke_run_delegation,
)
from orgos_api.models import AgentRun, AgentRunDeliverable, AgentRunEvent
from orgos_api.services import require_organization

router = APIRouter(prefix="/api/v1/organizations/{organization_id}/tasks", tags=["agent-execution"])


@router.post("/{task_id}/execution-runs", response_model=ExecutionRunRead, status_code=201)
async def post_run(
    organization_id: UUID, task_id: UUID, data: ExecutionRunCreate,
    session: AsyncSession = Depends(get_session),
) -> AgentRun:
    await require_organization(session, organization_id)
    return await create_run(session, organization_id, task_id, data.idempotency_key)


@router.get("/{task_id}/execution-runs", response_model=list[ExecutionRunRead])
async def get_runs(
    organization_id: UUID, task_id: UUID, session: AsyncSession = Depends(get_session),
) -> list[AgentRun]:
    await require_organization(session, organization_id)
    return await list_runs(session, organization_id, task_id)


@router.post("/{task_id}/execution-runs/{run_id}/approval", response_model=ExecutionRunRead)
async def post_approval(
    organization_id: UUID, task_id: UUID, run_id: UUID, data: ExecutionApprovalRequest,
    session: AsyncSession = Depends(get_session),
) -> AgentRun:
    await require_organization(session, organization_id)
    exists = await session.scalar(select(AgentRun).where(
        AgentRun.id == run_id, AgentRun.task_id == task_id, AgentRun.organization_id == organization_id,
    ))
    if exists is None:
        raise HTTPException(404, "Execution run not found")
    return await approve_run(session, organization_id, run_id, data.approved, data.reason)


@router.post(
    "/{task_id}/execution-runs/{run_id}/delegation/revoke",
    response_model=ExecutionRunRead,
)
async def post_delegation_revocation(
    organization_id: UUID,
    task_id: UUID,
    run_id: UUID,
    data: ExecutionCancelRequest,
    session: AsyncSession = Depends(get_session),
) -> AgentRun:
    await require_organization(session, organization_id)
    exists = await session.scalar(select(AgentRun).where(
        AgentRun.id == run_id,
        AgentRun.task_id == task_id,
        AgentRun.organization_id == organization_id,
    ))
    if exists is None:
        raise HTTPException(404, "Execution run not found")
    return await revoke_run_delegation(session, organization_id, run_id, data.reason)


@router.get("/{task_id}/execution-runs/{run_id}/events", response_model=list[ExecutionEventRead])
async def get_events(
    organization_id: UUID, task_id: UUID, run_id: UUID, session: AsyncSession = Depends(get_session),
) -> list[AgentRunEvent]:
    await require_organization(session, organization_id)
    exists = await session.scalar(select(AgentRun).where(
        AgentRun.id == run_id, AgentRun.task_id == task_id, AgentRun.organization_id == organization_id,
    ))
    if exists is None:
        raise HTTPException(404, "Execution run not found")
    require_current_agent_scope(str(exists.agent_id))
    rows = await session.scalars(select(AgentRunEvent).where(
        AgentRunEvent.run_id == run_id, AgentRunEvent.organization_id == organization_id,
    ).order_by(AgentRunEvent.occurred_at))
    return list(rows.all())


@router.get("/{task_id}/execution-runs/{run_id}/deliverables", response_model=list[DeliverableRead])
async def get_deliverables(
    organization_id: UUID, task_id: UUID, run_id: UUID, session: AsyncSession = Depends(get_session),
) -> list[AgentRunDeliverable]:
    await require_organization(session, organization_id)
    exists = await session.scalar(select(AgentRun).where(
        AgentRun.id == run_id, AgentRun.task_id == task_id, AgentRun.organization_id == organization_id,
    ))
    if exists is None:
        raise HTTPException(404, "Execution run not found")
    require_current_agent_scope(str(exists.agent_id))
    rows = await session.scalars(select(AgentRunDeliverable).where(
        AgentRunDeliverable.run_id == run_id, AgentRunDeliverable.organization_id == organization_id,
    ).order_by(AgentRunDeliverable.created_at))
    return list(rows.all())
