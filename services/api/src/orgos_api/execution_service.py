import hashlib
import json
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from fastapi import HTTPException
from orgos_domain.dispatch import RISK_RANK
from orgos_domain.execution import RunStatus, policy_for_risk
from orgos_domain.tasks import Task as DomainTask
from orgos_domain.tasks import TaskStatus, transition
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from orgos_api.execution_provider import ProviderError, provider_for
from orgos_api.models import (
    AgentCapability,
    AgentInstance,
    AgentRun,
    AgentRunDeliverable,
    AgentRunEvent,
    AuditEvent,
    Role,
    Task,
)

ACTIVE_RUNS = ["awaiting_approval", "queued", "running", "retry_wait"]


def action_hash(task: Task, agent: AgentInstance) -> str:
    payload = {
        "task_id": str(task.id), "agent_id": str(agent.id), "title": task.title,
        "description": task.description, "acceptance_criteria": task.acceptance_criteria,
        "risk_level": task.risk_level, "required_capabilities": task.required_capabilities,
        "budget_limit": task.budget_limit,
        "owner_role_id": str(task.owner_role_id) if task.owner_role_id else None,
        "provider": agent.provider,
        "model": agent.model,
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def add_event(session: AsyncSession, run: AgentRun, kind: str, payload: dict | None = None) -> None:
    session.add(AgentRunEvent(
        organization_id=run.organization_id, run_id=run.id, event_type=kind, payload=payload or {}
    ))


async def eligibility_error(
    session: AsyncSession, task: Task, agent: AgentInstance
) -> str | None:
    if agent.status not in {"configured", "active"} or not agent.dispatch_enabled:
        return "Assigned Agent is not available."
    if task.owner_role_id and agent.role_id != task.owner_role_id:
        return "Assigned Agent no longer holds the required role."
    role = await session.get(Role, agent.role_id)
    if role is None:
        return "Assigned Agent role is unavailable."
    if RISK_RANK.get(role.risk_ceiling, -1) < RISK_RANK.get(task.risk_level, 99):
        return "Agent role risk ceiling is below the task risk level."
    rows = await session.scalars(
        select(AgentCapability).where(AgentCapability.agent_id == agent.id)
    )
    capabilities = {
        item.code: item for item in rows
        if item.status == "active" and item.verified
    }
    for requirement in task.required_capabilities or []:
        capability = capabilities.get(requirement["code"])
        minimum = int(requirement.get("min_proficiency", 3))
        if capability is None or capability.proficiency < minimum:
            return f"Required verified capability is no longer available: {requirement['code']}"
    return None


async def create_run(
    session: AsyncSession, organization_id: UUID, task_id: UUID, key: str | None
) -> AgentRun:
    task = await session.scalar(select(Task).where(
        Task.id == task_id, Task.organization_id == organization_id
    ).with_for_update())
    if task is None:
        raise HTTPException(404, "Task not found")
    idempotency_key = key or str(uuid4())
    existing = await session.scalar(select(AgentRun).where(
        AgentRun.organization_id == organization_id, AgentRun.idempotency_key == idempotency_key
    ))
    if existing:
        if existing.task_id != task_id:
            raise HTTPException(409, "Idempotency key belongs to another task")
        return existing
    if task.status != "ready" or task.owner_agent_id is None:
        raise HTTPException(409, "Task must be assigned and ready")
    active = await session.scalar(select(AgentRun.id).where(
        AgentRun.task_id == task_id, AgentRun.status.in_(ACTIVE_RUNS)
    ))
    if active:
        raise HTTPException(409, "Task already has an active execution")
    agent = await session.scalar(select(AgentInstance).where(
        AgentInstance.id == task.owner_agent_id, AgentInstance.organization_id == organization_id
    ).with_for_update())
    if agent is None:
        raise HTTPException(409, "Assigned Agent is unavailable")
    ineligible = await eligibility_error(session, task, agent)
    if ineligible:
        raise HTTPException(409, ineligible)
    approval_required, max_attempts, _ = policy_for_risk(task.risk_level)
    status = RunStatus.AWAITING_APPROVAL.value if approval_required else RunStatus.QUEUED.value
    run = AgentRun(
        organization_id=organization_id, task_id=task.id, agent_id=agent.id, status=status,
        risk_level=task.risk_level, action_hash=action_hash(task, agent),
        idempotency_key=idempotency_key, max_attempts=max_attempts,
    )
    session.add(run)
    await session.flush()
    add_event(session, run, "run.created", {"status": status, "approval_required": approval_required})
    session.add(AuditEvent(
        organization_id=organization_id, actor_type="human", actor_id="human:local-dev",
        action="execution_run.created", aggregate_type="task", aggregate_id=task.id,
        payload={"run_id": str(run.id), "agent_id": str(agent.id), "status": status},
    ))
    await session.commit()
    await session.refresh(run)
    return run


async def approve_run(
    session: AsyncSession, organization_id: UUID, run_id: UUID, approved: bool, reason: str
) -> AgentRun:
    run = await session.scalar(select(AgentRun).where(
        AgentRun.id == run_id, AgentRun.organization_id == organization_id
    ).with_for_update())
    if run is None:
        raise HTTPException(404, "Execution run not found")
    if run.status != RunStatus.AWAITING_APPROVAL.value:
        raise HTTPException(409, "Run is not awaiting approval")
    task = await session.scalar(select(Task).where(Task.id == run.task_id))
    agent = await session.scalar(select(AgentInstance).where(AgentInstance.id == run.agent_id))
    if task is None or agent is None or action_hash(task, agent) != run.action_hash:
        raise HTTPException(409, "Execution scope changed; create a new run")
    ineligible = await eligibility_error(session, task, agent)
    if ineligible:
        raise HTTPException(409, ineligible)
    run.approved_by = "human:local-dev"
    run.approved_at = datetime.now(UTC)
    run.approval_reason = reason
    run.status = RunStatus.QUEUED.value if approved else RunStatus.REJECTED.value
    add_event(session, run, "run.approved" if approved else "run.rejected", {"reason": reason})
    session.add(AuditEvent(
        organization_id=organization_id, actor_type="human", actor_id="human:local-dev",
        action="execution_run.approved" if approved else "execution_run.rejected",
        aggregate_type="task", aggregate_id=task.id,
        payload={"run_id": str(run.id), "action_hash": run.action_hash, "reason": reason},
    ))
    await session.commit()
    await session.refresh(run)
    return run


async def list_runs(session: AsyncSession, organization_id: UUID, task_id: UUID) -> list[AgentRun]:
    task = await session.scalar(
        select(Task).where(Task.id == task_id, Task.organization_id == organization_id)
    )
    if task is None:
        raise HTTPException(404, "Task not found")
    rows = await session.scalars(select(AgentRun).where(
        AgentRun.organization_id == organization_id, AgentRun.task_id == task_id
    ).order_by(AgentRun.created_at.desc()))
    return list(rows.all())


async def claim_next_run(session: AsyncSession, worker_id: str) -> AgentRun | None:
    now = datetime.now(UTC)
    run = await session.scalar(select(AgentRun).where(or_(
        AgentRun.status == RunStatus.QUEUED.value,
        (AgentRun.status == RunStatus.RETRY_WAIT.value) & (AgentRun.next_attempt_at <= now),
        (AgentRun.status == RunStatus.RUNNING.value) & (AgentRun.lease_expires_at < now),
    )).order_by(AgentRun.created_at).with_for_update(skip_locked=True).limit(1))
    if run is None:
        return None
    task = await session.scalar(select(Task).where(Task.id == run.task_id).with_for_update())
    agent = await session.scalar(
        select(AgentInstance).where(AgentInstance.id == run.agent_id).with_for_update()
    )
    scope_valid = (
        task is not None
        and agent is not None
        and task.owner_agent_id == run.agent_id
        and action_hash(task, agent) == run.action_hash
    )
    ineligible = (
        await eligibility_error(session, task, agent)
        if task is not None and agent is not None
        else "Task or Agent record is missing."
    )
    if not scope_valid or ineligible:
        run.status = RunStatus.FAILED.value
        run.error_code = "execution_scope_changed"
        run.error_message = ineligible or "Task assignment or approved scope changed."
        run.completed_at = now
        add_event(session, run, "run.failed", {"code": run.error_code})
        await session.commit()
        return None
    if task.status not in {"ready", "running"}:
        run.status = RunStatus.CANCELLED.value
        run.completed_at = now
        add_event(session, run, "run.cancelled", {"reason": "task_not_ready"})
        await session.commit()
        return None
    active_count = await session.scalar(select(func.count(AgentRun.id)).where(
        AgentRun.agent_id == agent.id, AgentRun.status == RunStatus.RUNNING.value,
        AgentRun.id != run.id, AgentRun.lease_expires_at > now,
    ))
    if (active_count or 0) >= agent.max_concurrency:
        run.status = RunStatus.RETRY_WAIT.value
        run.next_attempt_at = now + timedelta(seconds=30)
        add_event(session, run, "run.capacity_deferred", {"active_runs": active_count})
        await session.commit()
        return None
    if task.status == "ready":
        task.status = transition(
            DomainTask(str(task.id), task.title, TaskStatus(task.status)), TaskStatus.RUNNING
        ).status.value
    run.status = RunStatus.RUNNING.value
    run.attempt_count += 1
    run.lease_owner = worker_id
    run.lease_expires_at = now + timedelta(seconds=180)
    run.started_at = run.started_at or now
    run.error_code = None
    run.error_message = None
    add_event(session, run, "run.claimed", {"worker_id": worker_id, "attempt": run.attempt_count})
    await session.commit()
    await session.refresh(run)
    return run


async def record_failure(
    session: AsyncSession, run_id: UUID, worker_id: str, code: str, message: str, retryable: bool
) -> None:
    run = await session.scalar(select(AgentRun).where(AgentRun.id == run_id).with_for_update())
    if run is None or run.status != RunStatus.RUNNING.value or run.lease_owner != worker_id:
        return
    now = datetime.now(UTC)
    run.error_code = code
    run.error_message = message[:2000]
    run.lease_owner = None
    run.lease_expires_at = None
    if retryable and run.attempt_count < run.max_attempts:
        delay = 30 * (2 ** (run.attempt_count - 1))
        run.status = RunStatus.RETRY_WAIT.value
        run.next_attempt_at = now + timedelta(seconds=delay)
        add_event(session, run, "run.retry_scheduled", {"code": code, "delay_seconds": delay})
    else:
        run.status = RunStatus.FAILED.value
        run.completed_at = now
        task = await session.get(Task, run.task_id)
        if task and task.status == "running":
            task.status = transition(
                DomainTask(str(task.id), task.title, TaskStatus(task.status)), TaskStatus.FAILED
            ).status.value
        add_event(session, run, "run.failed", {"code": code, "retryable": retryable})
    await session.commit()


async def execute_run(session: AsyncSession, run_id: UUID, worker_id: str) -> AgentRun:
    run = await session.scalar(select(AgentRun).where(AgentRun.id == run_id).with_for_update())
    if run is None or run.status != RunStatus.RUNNING.value or run.lease_owner != worker_id:
        raise RuntimeError("Worker does not own execution lease")
    task = await session.get(Task, run.task_id)
    agent = await session.get(AgentInstance, run.agent_id)
    role = await session.get(Role, agent.role_id) if agent else None
    if task is None or agent is None or role is None:
        await record_failure(
            session, run_id, worker_id, "execution_context_missing",
            "Task, Agent or Role record is missing.", False,
        )
        return await session.get(AgentRun, run_id)
    if action_hash(task, agent) != run.action_hash:
        await record_failure(
            session, run_id, worker_id, "execution_scope_changed",
            "Execution scope changed after authorization.", False,
        )
        return await session.get(AgentRun, run_id)
    task_data = {
        "id": str(task.id), "title": task.title, "description": task.description,
        "risk_level": task.risk_level, "acceptance_criteria": task.acceptance_criteria,
        "required_capabilities": task.required_capabilities,
    }
    agent_data = {"display_name": agent.display_name, "role_name": role.name, "model": agent.model}
    add_event(session, run, "provider.started", {"provider": agent.provider, "model": agent.model})
    await session.commit()
    try:
        provider = provider_for(agent.provider)
        content = await provider.generate(agent_data, task_data)
    except ProviderError as exc:
        await record_failure(session, run_id, worker_id, exc.code, str(exc), exc.retryable)
        return await session.get(AgentRun, run_id)
    except Exception as exc:
        await record_failure(session, run_id, worker_id, "execution_error", str(exc), True)
        return await session.get(AgentRun, run_id)
    run = await session.scalar(select(AgentRun).where(AgentRun.id == run_id).with_for_update())
    if run is None or run.status != RunStatus.RUNNING.value or run.lease_owner != worker_id:
        return run
    digest = hashlib.sha256(content.encode()).hexdigest()
    session.add(AgentRunDeliverable(
        organization_id=run.organization_id, run_id=run.id, kind="markdown", title=task.title,
        content=content,
        content_hash=digest,
        metadata_json={"provider": agent.provider, "model": agent.model},
    ))
    task.status = transition(
        DomainTask(str(task.id), task.title, TaskStatus(task.status)), TaskStatus.REVIEW
    ).status.value
    run.status = RunStatus.COMPLETED.value
    run.completed_at = datetime.now(UTC)
    run.lease_owner = None
    run.lease_expires_at = None
    add_event(session, run, "run.completed", {"deliverable_hash": digest})
    session.add(AuditEvent(
        organization_id=run.organization_id, actor_type="agent", actor_id=str(agent.id),
        action="execution_run.completed", aggregate_type="task", aggregate_id=task.id,
        payload={"run_id": str(run.id), "deliverable_hash": digest},
    ))
    await session.commit()
    await session.refresh(run)
    return run
