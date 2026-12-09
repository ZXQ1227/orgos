from datetime import UTC, datetime
from uuid import UUID

from fastapi import HTTPException
from orgos_domain.dispatch import RISK_RANK, STRATEGY_VERSION, rank_candidates
from orgos_domain.tasks import TaskStatus
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from orgos_api.api_authorization import current_actor_context, current_actor_identity
from orgos_api.config import settings
from orgos_api.dispatch_service import _candidate_pool, _requirements
from orgos_api.execution_service import create_run
from orgos_api.models import (
    AgentCapability,
    AgentInstance,
    AgentRun,
    AssignmentProposal,
    AuditEvent,
    Role,
    Task,
    TaskDependency,
)

GENERAL_EXECUTOR_ROLE_CODE = "general_executor"


def _build_draft_skill(task: Task, revision: int = 1, feedback: str | None = None) -> dict:
    """Build a declarative, non-executable draft skill specification for a task."""
    required = [item.get("code", "") for item in (task.required_capabilities or []) if item.get("code")]
    skill_code = required[0] if required else f"task.{str(task.id)[:8]}"
    return {
        "kind": "draft_skill",
        "executable": False,
        "revision": revision,
        "code": skill_code,
        "display_name": f"{task.title[:48]} · 执行技能草案",
        "purpose": task.description or task.title,
        "acceptance_criteria": list(task.acceptance_criteria or []),
        "required_capabilities": list(task.required_capabilities or []),
        "feedback_incorporated": feedback,
        "updated_at": datetime.now(UTC).isoformat(),
    }


async def _has_incomplete_dependencies(session: AsyncSession, task_id: UUID) -> bool:
    rows = await session.scalars(
        select(Task.status)
        .join(TaskDependency, TaskDependency.depends_on_task_id == Task.id)
        .where(TaskDependency.task_id == task_id)
    )
    return any(status != TaskStatus.DONE.value for status in rows.all())


async def _ensure_provision_role(
    session: AsyncSession, organization_id: UUID, task: Task
) -> Role | None:
    if task.owner_role_id is not None:
        role = await session.scalar(
            select(Role).where(Role.id == task.owner_role_id, Role.organization_id == organization_id)
        )
        if role is not None and RISK_RANK.get(role.risk_ceiling, -1) >= RISK_RANK.get(task.risk_level, 99):
            return role
        return None

    role = await session.scalar(
        select(Role).where(
            Role.organization_id == organization_id,
            Role.code == GENERAL_EXECUTOR_ROLE_CODE,
        )
    )
    if role is not None:
        return role

    role = Role(
        organization_id=organization_id,
        name="通用执行岗",
        code=GENERAL_EXECUTOR_ROLE_CODE,
        responsibility="系统自动装配的通用任务执行岗位（仅限低/中风险任务，默认无特权工具授权）",
        authority_scope=[],
        risk_ceiling="medium",
    )
    session.add(role)
    await session.flush()
    session.add(
        AuditEvent(
            organization_id=organization_id,
            actor_type="system",
            actor_id="orgos:orchestrator",
            action="role.auto_provisioned",
            aggregate_type="role",
            aggregate_id=role.id,
            payload={"code": role.code, "risk_ceiling": role.risk_ceiling, "task_id": str(task.id)},
        )
    )
    return role


def _default_provider_and_model() -> tuple[str, str]:
    if settings.resolved_llm_api_key and settings.resolved_llm_model:
        return "openai-compatible", settings.resolved_llm_model
    if settings.app_env != "production":
        return "mock", "local-mock"
    return "openai-compatible", settings.resolved_llm_model or "unconfigured"


async def _auto_provision_agent_and_skill(
    session: AsyncSession, organization_id: UUID, task: Task
) -> AgentInstance | None:
    # Security boundary: never auto-provision agents for high/critical risk tasks.
    if task.risk_level in {"high", "critical"}:
        task.status = TaskStatus.NEEDS_ATTENTION.value
        task.attention_reason = "high_risk_no_eligible_agent"
        session.add(
            AuditEvent(
                organization_id=organization_id,
                actor_type="system",
                actor_id="orgos:orchestrator",
                action="task.auto_provision_blocked_high_risk",
                aggregate_type="task",
                aggregate_id=task.id,
                payload={"risk_level": task.risk_level},
            )
        )
        return None

    role = await _ensure_provision_role(session, organization_id, task)
    if role is None:
        task.status = TaskStatus.NEEDS_ATTENTION.value
        task.attention_reason = "role_risk_ceiling_insufficient"
        return None

    req_codes = [item["code"] for item in (task.required_capabilities or []) if item.get("code")]
    label = req_codes[0] if req_codes else task.title[:24]
    provider, model = _default_provider_and_model()

    # Least-privilege auto-provisioned agent: zero tool grants by default.
    agent = AgentInstance(
        organization_id=organization_id,
        role_id=role.id,
        display_name=f"{label} 执行 Agent",
        provider=provider,
        model=model,
        status="active",
        dispatch_enabled=True,
        max_concurrency=3,
    )
    session.add(agent)
    await session.flush()

    for requirement in task.required_capabilities or []:
        code = requirement.get("code")
        if not code:
            continue
        proficiency = max(2, min(5, int(requirement.get("min_proficiency", 3))))
        session.add(
            AgentCapability(
                organization_id=organization_id,
                agent_id=agent.id,
                code=code,
                proficiency=proficiency,
                verified=False,
                status="active",
                evidence=f"auto_provisioned_for_task:{task.id}",
            )
        )

    task.owner_role_id = role.id
    task.owner_agent_id = agent.id
    task.auto_provisioned_agent = True
    task.draft_skill_json = _build_draft_skill(task, revision=1)

    session.add(
        AuditEvent(
            organization_id=organization_id,
            actor_type="system",
            actor_id="orgos:orchestrator",
            action="agent.auto_provisioned",
            aggregate_type="agent_instance",
            aggregate_id=agent.id,
            payload={
                "task_id": str(task.id),
                "role_id": str(role.id),
                "provider": provider,
                "model": model,
                "tool_grants": 0,
                "draft_skill_code": task.draft_skill_json["code"],
            },
        )
    )
    session.add(
        AuditEvent(
            organization_id=organization_id,
            actor_type="system",
            actor_id="orgos:orchestrator",
            action="task.auto_provisioned",
            aggregate_type="task",
            aggregate_id=task.id,
            payload={
                "agent_id": str(agent.id),
                "role_id": str(role.id),
                "draft_skill_code": task.draft_skill_json["code"],
            },
        )
    )
    await session.flush()
    return agent


async def orchestrate_task_start(
    session: AsyncSession,
    organization_id: UUID,
    task: Task,
    *,
    idempotency_key: str | None = None,
) -> AgentRun | None:
    """
    Automatic post-creation orchestration:
    1. Match the highest-ranked eligible Agent, or auto-provision a least-privilege Agent +
       declarative draft skill when none matches (low/medium risk only).
    2. Start an AgentRun immediately unless dependencies are incomplete, high-risk approval
       is required, or organization runtime controls pause execution.
    """
    now = datetime.now(UTC)

    if task.owner_agent_id is None:
        candidates = await _candidate_pool(session, organization_id, task)
        ranked = rank_candidates(
            candidates,
            _requirements(task),
            required_role_id=str(task.owner_role_id) if task.owner_role_id else None,
            task_risk=task.risk_level,
        )
        candidate_by_id = {c.agent_id: c for c in candidates}
        top = next((item for item in ranked if item.eligible), None)

        if top is not None:
            agent_uuid = UUID(top.agent_id)
            agent = await session.get(AgentInstance, agent_uuid)
            if agent is not None:
                task.owner_agent_id = agent.id
                if task.owner_role_id is None:
                    task.owner_role_id = agent.role_id
                task.auto_provisioned_agent = False
                if task.draft_skill_json is None:
                    task.draft_skill_json = _build_draft_skill(task, revision=1)
                snapshot = [
                    {
                        "agent_id": item.agent_id,
                        "display_name": candidate_by_id[item.agent_id].display_name,
                        "role_name": candidate_by_id[item.agent_id].role_name,
                        "eligible": item.eligible,
                        "score": item.score,
                        "reasons": list(item.reasons),
                    }
                    for item in ranked
                ]
                proposal = AssignmentProposal(
                    organization_id=organization_id,
                    task_id=task.id,
                    status="assigned",
                    strategy_version=STRATEGY_VERSION,
                    candidate_snapshot=snapshot,
                    selected_agent_id=agent.id,
                    decision_reason="auto_dispatched_on_task_creation",
                    decided_by="orgos:orchestrator",
                    decided_at=now,
                )
                session.add(proposal)
                session.add(
                    AuditEvent(
                        organization_id=organization_id,
                        actor_type="system",
                        actor_id="orgos:orchestrator",
                        action="dispatch.auto_assigned",
                        aggregate_type="task",
                        aggregate_id=task.id,
                        payload={
                            "agent_id": str(agent.id),
                            "score": top.score,
                            "strategy_version": STRATEGY_VERSION,
                        },
                    )
                )
                await session.flush()
        else:
            provisioned = await _auto_provision_agent_and_skill(session, organization_id, task)
            if provisioned is None:
                return None

    if await _has_incomplete_dependencies(session, task.id):
        task.status = TaskStatus.RUNNING.value
        task.attention_reason = None
        return None

    # Auto-start an execution run when an authenticated initiating principal is present.
    if current_actor_context.get() is None:
        task.status = TaskStatus.NEEDS_ATTENTION.value
        task.attention_reason = "missing_initiating_principal"
        return None

    try:
        return await create_run(
            session,
            organization_id,
            task.id,
            idempotency_key or f"auto-start:{task.id}",
            commit=False,
        )
    except HTTPException as exc:
        # Never fail task creation if the runtime is paused, at capacity, or delegation is unconfigured.
        task.status = TaskStatus.NEEDS_ATTENTION.value
        detail = str(exc.detail)
        if exc.status_code == 429:
            task.attention_reason = "runtime_paused_or_at_capacity"
        elif exc.status_code == 503:
            task.attention_reason = "worker_delegation_unavailable"
        else:
            task.attention_reason = detail[:200]
        session.add(
            AuditEvent(
                organization_id=organization_id,
                actor_type=current_actor_identity()[0],
                actor_id=current_actor_identity()[1],
                action="task.auto_start_deferred",
                aggregate_type="task",
                aggregate_id=task.id,
                payload={"status_code": exc.status_code, "detail": detail},
            )
        )
        return None


async def wake_dependent_tasks(
    session: AsyncSession, organization_id: UUID, completed_task_id: UUID
) -> list[UUID]:
    """Start downstream tasks whose prerequisites have all reached `done`."""
    dependent_ids = list(
        (
            await session.scalars(
                select(TaskDependency.task_id).where(
                    TaskDependency.depends_on_task_id == completed_task_id
                )
            )
        ).all()
    )
    started: list[UUID] = []
    for dep_task_id in dependent_ids:
        dep_task = await session.scalar(
            select(Task).where(
                Task.id == dep_task_id,
                Task.organization_id == organization_id,
                Task.status == TaskStatus.RUNNING.value,
            )
        )
        if dep_task is None:
            continue
        if await _has_incomplete_dependencies(session, dep_task.id):
            continue
        run = await orchestrate_task_start(
            session,
            organization_id,
            dep_task,
            idempotency_key=f"auto-wake:{dep_task.id}:{completed_task_id}",
        )
        if run is not None:
            started.append(dep_task.id)
    return started
