from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from orgos_api.dependencies import get_session
from orgos_api.execution_schemas import (
    ExecutionApprovalRequest,
    ExecutionCancelRequest,
    ExecutionEventRead,
    ExecutionRunRead,
    RuntimePolicyRead,
    RuntimePolicyUpdate,
    UsageSummaryRead,
)
from orgos_api.execution_service import approve_run, create_run, list_runs
from orgos_api.models import AgentRun, AgentRunDeliverable, AgentRunEvent
from orgos_api.runtime_governance import (
    cancel_run,
    get_policy,
    list_organization_runs,
    list_run_deliverables,
    list_run_events,
    retry_run,
    update_policy,
    usage_summary,
)
from orgos_api.services import require_organization

router = APIRouter(prefix="/api/v1/organizations/{organization_id}", tags=["execution-control"])


@router.get("/execution-runs", response_model=list[ExecutionRunRead])
async def get_organization_runs(
    organization_id: UUID,
    limit: int = Query(default=100, ge=1, le=500),
    session: AsyncSession = Depends(get_session),
) -> list[AgentRun]:
    await require_organization(session, organization_id)
    return await list_organization_runs(session, organization_id, limit)


@router.get("/runtime-policy", response_model=RuntimePolicyRead)
async def read_runtime_policy(
    organization_id: UUID, session: AsyncSession = Depends(get_session)
) -> dict:
    await require_organization(session, organization_id)
    return await get_policy(session, organization_id)


@router.put("/runtime-policy", response_model=RuntimePolicyRead)
async def put_runtime_policy(
    organization_id: UUID,
    data: RuntimePolicyUpdate,
    session: AsyncSession = Depends(get_session),
) -> AgentRun:
    await require_organization(session, organization_id)
    return await update_policy(session, organization_id, data.model_dump())


@router.get("/runtime-usage", response_model=UsageSummaryRead)
async def get_runtime_usage(
    organization_id: UUID, session: AsyncSession = Depends(get_session)
) -> dict:
    await require_organization(session, organization_id)
    return await usage_summary(session, organization_id)


@router.post("/execution-runs/{run_id}/cancel", response_model=ExecutionRunRead)
async def post_cancel(
    organization_id: UUID,
    run_id: UUID,
    data: ExecutionCancelRequest,
    session: AsyncSession = Depends(get_session),
) -> AgentRun:
    await require_organization(session, organization_id)
    return await cancel_run(session, organization_id, run_id, data.reason)


@router.post("/execution-runs/{run_id}/retry", response_model=ExecutionRunRead)
async def post_retry(
    organization_id: UUID,
    run_id: UUID,
    data: ExecutionCancelRequest,
    session: AsyncSession = Depends(get_session),
) -> AgentRun:
    await require_organization(session, organization_id)
    return await retry_run(session, organization_id, run_id, data.reason)


@router.get("/execution-runs/{run_id}/events", response_model=list[ExecutionEventRead])
async def get_run_events(
    organization_id: UUID, run_id: UUID, session: AsyncSession = Depends(get_session)
) -> list[AgentRunEvent]:
    await require_organization(session, organization_id)
    return await list_run_events(session, organization_id, run_id)


@router.get("/execution-runs/{run_id}/deliverables")
async def get_run_deliverables(
    organization_id: UUID, run_id: UUID, session: AsyncSession = Depends(get_session)
) -> list[AgentRunDeliverable]:
    await require_organization(session, organization_id)
    return await list_run_deliverables(session, organization_id, run_id)


@router.post(
    "/tasks/{task_id}/execution-runs/{run_id}/approval", response_model=ExecutionRunRead
)
async def post_run_approval(
    organization_id: UUID,
    task_id: UUID,
    run_id: UUID,
    data: ExecutionApprovalRequest,
    session: AsyncSession = Depends(get_session),
) -> AgentRun:
    await require_organization(session, organization_id)
    exists = await session.scalar(
        select(AgentRun.id).where(
            AgentRun.id == run_id,
            AgentRun.task_id == task_id,
            AgentRun.organization_id == organization_id,
        )
    )
    if exists is None:
        raise HTTPException(404, "Execution run not found")
    return await approve_run(session, organization_id, run_id, data.approved, data.reason)
