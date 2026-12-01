from datetime import UTC, datetime
from uuid import UUID

from fastapi import HTTPException
from orgos_domain.execution import RunStatus
from orgos_domain.tasks import Task as DomainTask
from orgos_domain.tasks import TaskStatus, transition
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from orgos_api.api_authorization import (
    current_actor_agent_ids,
    current_actor_identity,
    require_current_agent_scope,
)
from orgos_api.execution_service import ACTIVE_RUNS, add_event, enforce_runtime_policy, month_window
from orgos_api.models import (
    AgentRun,
    AgentRunDeliverable,
    AgentRunEvent,
    AgentUsageRecord,
    AuditEvent,
    OrganizationRuntimePolicy,
    Task,
)


async def get_policy(session: AsyncSession, organization_id: UUID) -> dict:
    item = await session.scalar(
        select(OrganizationRuntimePolicy).where(
            OrganizationRuntimePolicy.organization_id == organization_id
        )
    )
    if item is None:
        return {
            "organization_id": organization_id,
            "monthly_budget_micros": None,
            "max_run_cost_micros": None,
            "max_active_runs": 5,
            "paused": False,
            "pause_reason": None,
            "updated_at": datetime.now(UTC),
        }
    return item


async def update_policy(
    session: AsyncSession, organization_id: UUID, data: dict
) -> OrganizationRuntimePolicy:
    item = await session.scalar(
        select(OrganizationRuntimePolicy)
        .where(OrganizationRuntimePolicy.organization_id == organization_id)
        .with_for_update()
    )
    if item is None:
        item = OrganizationRuntimePolicy(organization_id=organization_id, **data)
        session.add(item)
    else:
        for key, value in data.items():
            setattr(item, key, value)
    if item.paused and not item.pause_reason:
        item.pause_reason = "Paused by organization operator."
    if not item.paused:
        item.pause_reason = None
    await session.flush()
    session.add(AuditEvent(
        organization_id=organization_id,
        actor_type=current_actor_identity()[0],
        actor_id=current_actor_identity()[1],
        action="runtime_policy.updated",
        aggregate_type="organization",
        aggregate_id=organization_id,
        payload=data,
    ))
    await session.commit()
    await session.refresh(item)
    return item


async def usage_summary(session: AsyncSession, organization_id: UUID) -> dict:
    if current_actor_agent_ids() is not None:
        raise HTTPException(403, "Organization-wide usage requires access to all Agents.")
    start, end = month_window()
    records = await session.execute(
        select(
            func.coalesce(func.sum(AgentUsageRecord.cost_micros), 0),
            func.coalesce(func.sum(AgentUsageRecord.input_tokens), 0),
            func.coalesce(func.sum(AgentUsageRecord.output_tokens), 0),
        ).where(
            AgentUsageRecord.organization_id == organization_id,
            AgentUsageRecord.recorded_at >= start,
            AgentUsageRecord.recorded_at < end,
        )
    )
    cost, input_tokens, output_tokens = records.one()
    unpriced = await session.scalar(
        select(func.count(AgentRun.id)).where(
            AgentRun.organization_id == organization_id,
            AgentRun.created_at >= start,
            AgentRun.created_at < end,
            AgentRun.status.in_(
                [RunStatus.COMPLETED.value, RunStatus.FAILED.value, RunStatus.CANCELLED.value]
            ),
            AgentRun.attempt_count > 0,
            AgentRun.cost_status == "unpriced",
        )
    )
    counts = await session.execute(
        select(AgentRun.status, func.count(AgentRun.id))
        .where(
            AgentRun.organization_id == organization_id,
            AgentRun.created_at >= start,
            AgentRun.created_at < end,
        )
        .group_by(AgentRun.status)
    )
    by_status = dict(counts.all())
    priced = int(cost or 0)
    return {
        "organization_id": organization_id,
        "currency": "USD",
        "period_start": start,
        "period_end": end,
        "total_cost_micros": priced,
        "priced_cost_micros": priced,
        "unpriced_runs": int(unpriced or 0),
        "input_tokens": int(input_tokens or 0),
        "output_tokens": int(output_tokens or 0),
        "active_runs": sum(int(by_status.get(status, 0)) for status in ACTIVE_RUNS),
        "completed_runs": int(by_status.get("completed", 0)),
        "failed_runs": int(by_status.get("failed", 0)),
    }


async def list_organization_runs(
    session: AsyncSession, organization_id: UUID, limit: int = 100
) -> list[AgentRun]:
    query = select(AgentRun).where(AgentRun.organization_id == organization_id)
    allowed_agents = current_actor_agent_ids()
    if allowed_agents is not None:
        scoped_ids = []
        for value in allowed_agents:
            try:
                scoped_ids.append(UUID(value))
            except ValueError:
                continue
        if not scoped_ids:
            return []
        query = query.where(AgentRun.agent_id.in_(scoped_ids))
    rows = await session.scalars(query.order_by(AgentRun.created_at.desc()).limit(limit))
    return list(rows.all())


async def cancel_run(
    session: AsyncSession, organization_id: UUID, run_id: UUID, reason: str
) -> AgentRun:
    run = await session.scalar(
        select(AgentRun)
        .where(AgentRun.id == run_id, AgentRun.organization_id == organization_id)
        .with_for_update()
    )
    if run is None:
        raise HTTPException(404, "Execution run not found")
    require_current_agent_scope(str(run.agent_id))
    if run.status not in ACTIVE_RUNS:
        raise HTTPException(409, "Only active execution runs can be cancelled")
    if run.cancel_requested_at is not None:
        raise HTTPException(409, "Cancellation has already been requested")
    now = datetime.now(UTC)
    if run.status == RunStatus.RUNNING.value:
        run.cancel_requested_at = now
        run.cancel_requested_by = current_actor_identity()[1]
        run.cancel_reason = reason
        add_event(session, run, "run.cancel_requested", {"reason": reason})
    else:
        run.status = RunStatus.CANCELLED.value
        run.completed_at = now
        run.cancel_requested_at = now
        run.cancel_requested_by = current_actor_identity()[1]
        run.cancel_reason = reason
        add_event(session, run, "run.cancelled", {"reason": reason})
    session.add(AuditEvent(
        organization_id=organization_id,
        actor_type=current_actor_identity()[0],
        actor_id=current_actor_identity()[1],
        action="execution_run.cancel_requested",
        aggregate_type="task",
        aggregate_id=run.task_id,
        payload={"run_id": str(run.id), "reason": reason},
    ))
    await session.commit()
    await session.refresh(run)
    return run


async def retry_run(
    session: AsyncSession, organization_id: UUID, run_id: UUID, reason: str
) -> AgentRun:
    run = await session.scalar(
        select(AgentRun)
        .where(AgentRun.id == run_id, AgentRun.organization_id == organization_id)
        .with_for_update()
    )
    if run is None:
        raise HTTPException(404, "Execution run not found")
    require_current_agent_scope(str(run.agent_id))
    if run.status not in {RunStatus.FAILED.value, RunStatus.CANCELLED.value}:
        raise HTTPException(409, "Only failed or cancelled runs can be manually retried")
    if run.delegation_revoked_at is not None:
        raise HTTPException(
            409,
            "A revoked execution cannot be retried; create a new run under a current principal.",
        )
    await enforce_runtime_policy(session, organization_id)
    task = await session.scalar(
        select(Task).where(Task.id == run.task_id, Task.organization_id == organization_id)
        .with_for_update()
    )
    if task is None or task.owner_agent_id != run.agent_id:
        raise HTTPException(409, "Task assignment changed; dispatch the task again")
    if task.status in {"failed", "cancelled"}:
        task.status = transition(
            DomainTask(str(task.id), task.title, TaskStatus(task.status)), TaskStatus.READY
        ).status.value
    if task.status != "ready":
        raise HTTPException(409, "Task must be ready before retry")
    run.max_attempts = run.attempt_count + 3
    run.error_code = None
    run.error_message = None
    run.completed_at = None
    run.started_at = None
    run.next_attempt_at = None
    run.cancel_requested_at = None
    run.cancel_requested_by = None
    run.cancel_reason = None
    run.lease_owner = None
    run.lease_expires_at = None
    run.approved_by = None
    run.approved_at = None
    run.approval_reason = None
    approval_required = run.risk_level in {"high", "critical"}
    run.status = (
        RunStatus.AWAITING_APPROVAL.value if approval_required else RunStatus.QUEUED.value
    )
    add_event(
        session,
        run,
        "run.manually_retried",
        {"reason": reason, "approval_required": approval_required},
    )
    session.add(AuditEvent(
        organization_id=organization_id,
        actor_type=current_actor_identity()[0],
        actor_id=current_actor_identity()[1],
        action="execution_run.manually_retried",
        aggregate_type="task",
        aggregate_id=task.id,
        payload={"run_id": str(run.id), "reason": reason},
    ))
    await session.commit()
    await session.refresh(run)
    return run


async def list_run_events(
    session: AsyncSession, organization_id: UUID, run_id: UUID
) -> list[AgentRunEvent]:
    run = await session.scalar(
        select(AgentRun).where(
            AgentRun.id == run_id, AgentRun.organization_id == organization_id
        )
    )
    if run is None:
        raise HTTPException(404, "Execution run not found")
    require_current_agent_scope(str(run.agent_id))
    rows = await session.scalars(
        select(AgentRunEvent)
        .where(AgentRunEvent.run_id == run_id, AgentRunEvent.organization_id == organization_id)
        .order_by(AgentRunEvent.occurred_at)
    )
    return list(rows.all())


async def list_run_deliverables(
    session: AsyncSession, organization_id: UUID, run_id: UUID
) -> list[AgentRunDeliverable]:
    run = await session.scalar(
        select(AgentRun).where(
            AgentRun.id == run_id, AgentRun.organization_id == organization_id
        )
    )
    if run is None:
        raise HTTPException(404, "Execution run not found")
    require_current_agent_scope(str(run.agent_id))
    rows = await session.scalars(
        select(AgentRunDeliverable)
        .where(
            AgentRunDeliverable.run_id == run_id,
            AgentRunDeliverable.organization_id == organization_id,
        )
        .order_by(AgentRunDeliverable.created_at)
    )
    return list(rows.all())
