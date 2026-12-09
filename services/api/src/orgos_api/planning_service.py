import hashlib
import json
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from orgos_api.api_authorization import current_actor_context, current_actor_identity
from orgos_api.approval_auth import require_scoped_permission
from orgos_api.models import (
    AgentInstance,
    AgentRun,
    AgentRunDeliverable,
    Approval,
    AuditEvent,
    Department,
    Goal,
    Organization,
    PlanProposal,
    Role,
    Task,
    TaskDependency,
)
from orgos_api.planner import PlannerNotConfiguredError, PlannerProviderError, generate_goal_plan
from orgos_api.planning_schemas import GoalLaunchRequest, PlanDraft, PlanReviseRequest
from orgos_api.services import create_goal, require_organization


def plan_payload(draft: PlanDraft) -> dict:
    return draft.model_dump(mode="json")


def proposal_payload(proposal: PlanProposal) -> dict:
    return {
        "title": proposal.title,
        "goal_interpretation": proposal.goal_interpretation,
        "summary": proposal.summary,
        "assumptions": proposal.assumptions,
        "risks": proposal.risks,
        "tasks": proposal.tasks,
    }


def content_hash(payload: dict) -> str:
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


async def build_plan_context(
    session: AsyncSession, organization_id: UUID, goal: Goal, extra_context: str | None
) -> dict:
    organization = await session.get(Organization, organization_id)
    roles = await session.scalars(
        select(Role).where(Role.organization_id == organization_id).order_by(Role.name)
    )
    departments = await session.scalars(
        select(Department)
        .where(Department.organization_id == organization_id)
        .order_by(Department.name)
    )
    return {
        "organization": {"name": organization.name, "description": organization.description},
        "goal": {
            "title": goal.title,
            "description": goal.description,
            "success_metrics": goal.success_metrics,
            "due_at": goal.due_at.isoformat() if goal.due_at else None,
        },
        "organization_structure": {
            "departments": [{"name": item.name, "slug": item.slug} for item in departments],
            "roles": [
                {
                    "name": item.name,
                    "code": item.code,
                    "responsibility": item.responsibility,
                    "risk_ceiling": item.risk_ceiling,
                }
                for item in roles
            ],
        },
        "additional_user_context": extra_context,
    }


async def validate_role_codes(
    session: AsyncSession, organization_id: UUID, draft: PlanDraft
) -> None:
    codes = {task.owner_role_code for task in draft.tasks if task.owner_role_code}
    if not codes:
        return
    roles = await session.scalars(
        select(Role).where(Role.organization_id == organization_id, Role.code.in_(codes))
    )
    unknown = codes - {role.code for role in roles}
    if unknown:
        raise HTTPException(
            status_code=422,
            detail=f"Plan references unknown role codes: {', '.join(sorted(unknown))}",
        )


async def create_plan_proposal(
    session: AsyncSession, organization_id: UUID, goal_id: UUID, extra_context: str | None
) -> PlanProposal:
    goal = await session.scalar(
        select(Goal).where(Goal.id == goal_id, Goal.organization_id == organization_id)
    )
    if goal is None:
        raise HTTPException(status_code=404, detail="Goal not found")
    context = await build_plan_context(session, organization_id, goal, extra_context)
    draft, provider, model = await generate_goal_plan(context)
    await validate_role_codes(session, organization_id, draft)
    payload = plan_payload(draft)
    proposal = PlanProposal(
        organization_id=organization_id,
        goal_id=goal_id,
        status="pending_approval",
        provider=provider,
        model=model,
        title=draft.title,
        goal_interpretation=draft.goal_interpretation,
        summary=draft.summary,
        assumptions=draft.assumptions,
        risks=draft.risks,
        tasks=[task.model_dump(mode="json") for task in draft.tasks],
        content_hash=content_hash(payload),
    )
    session.add(proposal)
    if goal.status in {"draft", "planning"}:
        goal.status = "pending_approval"
    await session.flush()
    session.add(
        AuditEvent(
            organization_id=organization_id,
            actor_type="system",
            actor_id="orgos:planner",
            action="plan.proposed",
            aggregate_type="plan_proposal",
            aggregate_id=proposal.id,
            payload={"goal_id": str(goal_id), "content_hash": proposal.content_hash},
        )
    )
    await session.commit()
    await session.refresh(proposal)
    return proposal


async def revise_plan_proposal(
    session: AsyncSession,
    organization_id: UUID,
    proposal_id: UUID,
    data: PlanReviseRequest,
) -> PlanProposal:
    proposal = await session.scalar(
        select(PlanProposal)
        .where(PlanProposal.id == proposal_id, PlanProposal.organization_id == organization_id)
        .with_for_update()
    )
    if proposal is None:
        raise HTTPException(status_code=404, detail="Plan proposal not found")
    if proposal.status != "pending_approval":
        raise HTTPException(status_code=409, detail="Only pending plans can be revised")
    draft = PlanDraft.model_validate(data.model_dump())
    await validate_role_codes(session, organization_id, draft)
    payload = plan_payload(draft)
    proposal.title = draft.title
    proposal.goal_interpretation = draft.goal_interpretation
    proposal.summary = draft.summary
    proposal.assumptions = draft.assumptions
    proposal.risks = draft.risks
    proposal.tasks = [task.model_dump(mode="json") for task in draft.tasks]
    proposal.content_hash = content_hash(payload)
    session.add(
        AuditEvent(
            organization_id=organization_id,
            actor_type=current_actor_identity()[0],
            actor_id=current_actor_identity()[1],
            action="plan.revised",
            aggregate_type="plan_proposal",
            aggregate_id=proposal.id,
            payload={"content_hash": proposal.content_hash},
        )
    )
    await session.commit()
    await session.refresh(proposal)
    return proposal


async def decide_plan(
    session: AsyncSession,
    organization_id: UUID,
    proposal_id: UUID,
    decision: str,
    expected_hash: str,
    comment: str | None,
) -> PlanProposal:
    proposal = await session.scalar(
        select(PlanProposal)
        .where(PlanProposal.id == proposal_id, PlanProposal.organization_id == organization_id)
        .with_for_update()
    )
    if proposal is None:
        raise HTTPException(status_code=404, detail="Plan proposal not found")
    if proposal.status != "pending_approval":
        raise HTTPException(status_code=409, detail="Plan is no longer awaiting approval")
    if proposal.content_hash != expected_hash:
        raise HTTPException(
            status_code=409,
            detail="Plan changed after it was reviewed. Reload the latest version before deciding.",
        )
    if content_hash(proposal_payload(proposal)) != proposal.content_hash:
        raise HTTPException(status_code=409, detail="Stored plan content failed integrity validation")
    session.add(
        Approval(
            organization_id=organization_id,
            proposal_id=proposal.id,
            decision=decision,
            action_hash=proposal.content_hash,
            actor_id=current_actor_identity()[1],
            comment=comment,
        )
    )
    proposal.status = "approved" if decision == "approve" else "rejected"
    session.add(
        AuditEvent(
            organization_id=organization_id,
            actor_type=current_actor_identity()[0],
            actor_id=current_actor_identity()[1],
            action="plan.approved" if decision == "approve" else "plan.rejected",
            aggregate_type="plan_proposal",
            aggregate_id=proposal.id,
            payload={"content_hash": proposal.content_hash, "comment": comment},
        )
    )
    await session.commit()
    await session.refresh(proposal)
    return proposal


async def apply_approved_plan(
    session: AsyncSession, organization_id: UUID, proposal_id: UUID
) -> tuple[PlanProposal, list[UUID]]:
    proposal = await session.scalar(
        select(PlanProposal)
        .where(PlanProposal.id == proposal_id, PlanProposal.organization_id == organization_id)
        .with_for_update()
    )
    if proposal is None:
        raise HTTPException(status_code=404, detail="Plan proposal not found")
    if proposal.status == "applied":
        return proposal, [UUID(item) for item in proposal.applied_task_ids]
    if proposal.status != "approved":
        raise HTTPException(status_code=409, detail="Plan must be approved before it can be applied")
    if content_hash(proposal_payload(proposal)) != proposal.content_hash:
        raise HTTPException(status_code=409, detail="Stored plan content failed integrity validation")
    approval = await session.scalar(
        select(Approval)
        .where(
            Approval.proposal_id == proposal.id,
            Approval.decision == "approve",
            Approval.action_hash == proposal.content_hash,
        )
        .order_by(Approval.created_at.desc())
        .limit(1)
    )
    if approval is None:
        raise HTTPException(status_code=409, detail="No approval exists for the current plan version")

    role_codes = {item.get("owner_role_code") for item in proposal.tasks if item.get("owner_role_code")}
    roles_result = await session.scalars(
        select(Role).where(Role.organization_id == organization_id, Role.code.in_(role_codes))
    ) if role_codes else None
    role_by_code = {role.code: role for role in roles_result} if roles_result else {}
    if role_codes - set(role_by_code):
        raise HTTPException(status_code=409, detail="A proposed owner role no longer exists")

    created: list[Task] = []
    for item in proposal.tasks:
        role = role_by_code.get(item.get("owner_role_code"))
        task = Task(
            organization_id=organization_id,
            goal_id=proposal.goal_id,
            title=item["title"],
            description=item["description"],
            owner_role_id=role.id if role else None,
            acceptance_criteria=item["acceptance_criteria"],
            risk_level=item.get("risk_level", "low"),
            required_capabilities=item.get("required_capabilities", []),
            status="running",
        )
        session.add(task)
        created.append(task)
    await session.flush()

    for index, item in enumerate(proposal.tasks):
        for dependency_index in item.get("depends_on", []):
            session.add(
                TaskDependency(
                    task_id=created[index].id,
                    depends_on_task_id=created[dependency_index].id,
                )
            )
    await session.flush()

    from orgos_api.task_orchestrator import orchestrate_task_start

    for task in created:
        await orchestrate_task_start(session, organization_id, task)

    proposal.status = "applied"
    proposal.applied_task_ids = [str(task.id) for task in created]
    goal = await session.get(Goal, proposal.goal_id)
    if goal is not None:
        goal.status = "in_progress"
        goal.completed_at = None
    session.add(
        AuditEvent(
            organization_id=organization_id,
            actor_type="system",
            actor_id="orgos:planner",
            action="plan.applied",
            aggregate_type="plan_proposal",
            aggregate_id=proposal.id,
            payload={"task_ids": proposal.applied_task_ids},
        )
    )
    await session.commit()
    await session.refresh(proposal)
    return proposal, [task.id for task in created]


async def launch_goal_with_plan(
    session: AsyncSession,
    organization_id: UUID,
    data: GoalLaunchRequest,
) -> tuple[Goal, PlanProposal | None, str | None]:
    """Create a Goal and immediately generate its AI execution plan in one step."""
    goal = await create_goal(
        session,
        organization_id,
        {
            "title": data.title.strip(),
            "description": (data.description or "").strip() or data.title.strip(),
            "success_metrics": list(data.success_metrics or []),
            "due_at": data.due_at,
        },
    )
    goal.status = "planning"
    await session.commit()
    await session.refresh(goal)

    try:
        proposal = await create_plan_proposal(
            session, organization_id, goal.id, data.planning_context
        )
        await session.refresh(goal)
        return goal, proposal, None
    except (PlannerNotConfiguredError, PlannerProviderError) as exc:
        goal.status = "draft"
        await session.commit()
        await session.refresh(goal)
        return goal, None, str(exc)


async def approve_and_apply_plan(
    session: AsyncSession,
    organization_id: UUID,
    proposal_id: UUID,
    expected_hash: str,
    comment: str | None = None,
) -> tuple[PlanProposal, Goal, list[Task]]:
    """Atomically approve a content-hash-bound plan, materialize its tasks, and start execution."""
    actor = current_actor_context.get()
    if actor is not None:
        require_scoped_permission(actor, str(organization_id), "planning.apply")

    proposal = await session.scalar(
        select(PlanProposal)
        .where(PlanProposal.id == proposal_id, PlanProposal.organization_id == organization_id)
        .with_for_update()
    )
    if proposal is None:
        raise HTTPException(status_code=404, detail="Plan proposal not found")
    if proposal.status == "applied":
        existing_tasks = list(
            (
                await session.scalars(
                    select(Task).where(
                        Task.organization_id == organization_id,
                        Task.goal_id == proposal.goal_id,
                    )
                )
            ).all()
        )
        goal = await session.get(Goal, proposal.goal_id)
        if goal is None:
            raise HTTPException(status_code=404, detail="Goal not found")
        return proposal, goal, existing_tasks
    if proposal.status != "pending_approval":
        raise HTTPException(status_code=409, detail="Plan is no longer awaiting approval")
    if proposal.content_hash != expected_hash:
        raise HTTPException(
            status_code=409,
            detail="Plan changed after it was reviewed. Reload the latest version before deciding.",
        )
    if content_hash(proposal_payload(proposal)) != proposal.content_hash:
        raise HTTPException(status_code=409, detail="Stored plan content failed integrity validation")

    role_codes = {
        item.get("owner_role_code") for item in proposal.tasks if item.get("owner_role_code")
    }
    roles_result = (
        await session.scalars(
            select(Role).where(Role.organization_id == organization_id, Role.code.in_(role_codes))
        )
        if role_codes
        else None
    )
    role_by_code = {role.code: role for role in roles_result} if roles_result else {}
    if role_codes - set(role_by_code):
        raise HTTPException(status_code=409, detail="A proposed owner role no longer exists")

    actor_type, actor_id = current_actor_identity()
    session.add(
        Approval(
            organization_id=organization_id,
            proposal_id=proposal.id,
            decision="approve",
            action_hash=proposal.content_hash,
            actor_id=actor_id,
            comment=comment or "Approved and launched from workbench",
        )
    )
    session.add(
        AuditEvent(
            organization_id=organization_id,
            actor_type=actor_type,
            actor_id=actor_id,
            action="plan.approved",
            aggregate_type="plan_proposal",
            aggregate_id=proposal.id,
            payload={"content_hash": proposal.content_hash, "comment": comment},
        )
    )

    created: list[Task] = []
    for item in proposal.tasks:
        role = role_by_code.get(item.get("owner_role_code"))
        criteria = [
            str(c).strip() for c in (item.get("acceptance_criteria") or []) if str(c).strip()
        ]
        if not criteria:
            criteria = [f"完成「{item['title'][:80]}」并产出结构化可核验交付物"]
        task = Task(
            organization_id=organization_id,
            goal_id=proposal.goal_id,
            title=item["title"],
            description=item["description"],
            owner_role_id=role.id if role else None,
            acceptance_criteria=criteria,
            risk_level=item.get("risk_level", "low"),
            required_capabilities=item.get("required_capabilities", []),
            status="running",
        )
        session.add(task)
        created.append(task)
    await session.flush()

    for index, item in enumerate(proposal.tasks):
        for dependency_index in item.get("depends_on", []):
            session.add(
                TaskDependency(
                    task_id=created[index].id,
                    depends_on_task_id=created[dependency_index].id,
                )
            )
    await session.flush()

    from orgos_api.task_orchestrator import orchestrate_task_start

    for task in created:
        await orchestrate_task_start(session, organization_id, task)

    proposal.status = "applied"
    proposal.applied_task_ids = [str(task.id) for task in created]
    goal = await session.get(Goal, proposal.goal_id)
    if goal is None:
        raise HTTPException(status_code=404, detail="Goal not found")
    goal.status = "in_progress"
    goal.completed_at = None

    session.add(
        AuditEvent(
            organization_id=organization_id,
            actor_type="system",
            actor_id="orgos:planner",
            action="plan.applied",
            aggregate_type="plan_proposal",
            aggregate_id=proposal.id,
            payload={"task_ids": proposal.applied_task_ids, "atomic_launch": True},
        )
    )
    await session.commit()
    await session.refresh(proposal)
    await session.refresh(goal)
    for task in created:
        await session.refresh(task)
    return proposal, goal, created


async def regenerate_plan_proposal(
    session: AsyncSession,
    organization_id: UUID,
    proposal_id: UUID,
    feedback: str,
) -> PlanProposal:
    """Regenerate a pending plan proposal incorporating user natural-language feedback."""
    prior = await session.scalar(
        select(PlanProposal)
        .where(PlanProposal.id == proposal_id, PlanProposal.organization_id == organization_id)
        .with_for_update()
    )
    if prior is None:
        raise HTTPException(status_code=404, detail="Plan proposal not found")
    if prior.status != "pending_approval":
        raise HTTPException(status_code=409, detail="Only pending plans can be regenerated")

    prior_context = (
        f"上一版计划标题：{prior.title}\n"
        f"上一版摘要：{prior.summary}\n"
        f"用户最新调整要求：{feedback.strip()}"
    )
    prior.status = "rejected"
    actor_type, actor_id = current_actor_identity()
    session.add(
        AuditEvent(
            organization_id=organization_id,
            actor_type=actor_type,
            actor_id=actor_id,
            action="plan.superseded",
            aggregate_type="plan_proposal",
            aggregate_id=prior.id,
            payload={"feedback": feedback.strip()},
        )
    )
    await session.flush()
    return await create_plan_proposal(session, organization_id, prior.goal_id, prior_context)


async def get_goals_workspace(session: AsyncSession, organization_id: UUID) -> dict:
    """Return unified Command Center snapshot for an organization in one read."""
    await require_organization(session, organization_id)
    goals = list(
        (
            await session.scalars(
                select(Goal)
                .where(Goal.organization_id == organization_id)
                .order_by(Goal.updated_at.desc(), Goal.created_at.desc())
            )
        ).all()
    )
    plans = list(
        (
            await session.scalars(
                select(PlanProposal)
                .where(PlanProposal.organization_id == organization_id)
                .order_by(PlanProposal.created_at.desc())
            )
        ).all()
    )
    tasks = list(
        (
            await session.scalars(
                select(Task)
                .where(Task.organization_id == organization_id)
                .order_by(Task.created_at.asc(), Task.id.asc())
            )
        ).all()
    )
    task_ids = [t.id for t in tasks]
    deps_rows = (
        list(
            (
                await session.scalars(
                    select(TaskDependency).where(TaskDependency.task_id.in_(task_ids))
                )
            ).all()
        )
        if task_ids
        else []
    )
    deps_by_task: dict[str, list[str]] = {}
    for dep in deps_rows:
        deps_by_task.setdefault(str(dep.task_id), []).append(str(dep.depends_on_task_id))

    runs = list(
        (
            await session.scalars(
                select(AgentRun)
                .where(AgentRun.organization_id == organization_id)
                .order_by(AgentRun.created_at.desc())
                .limit(300)
            )
        ).all()
    )
    latest_run_by_task: dict[str, dict] = {}
    run_id_to_task_id: dict[UUID, UUID] = {}
    for run in runs:
        run_id_to_task_id[run.id] = run.task_id
        key = str(run.task_id)
        if key not in latest_run_by_task:
            latest_run_by_task[key] = {
                "id": str(run.id),
                "task_id": key,
                "agent_id": str(run.agent_id),
                "status": run.status,
                "risk_level": run.risk_level,
                "attempt_count": run.attempt_count,
                "max_attempts": run.max_attempts,
                "error_code": run.error_code,
                "error_message": run.error_message,
                "created_at": run.created_at.isoformat() if run.created_at else None,
                "completed_at": run.completed_at.isoformat() if run.completed_at else None,
            }

    deliverables = list(
        (
            await session.scalars(
                select(AgentRunDeliverable)
                .where(AgentRunDeliverable.organization_id == organization_id)
                .order_by(AgentRunDeliverable.created_at.desc())
                .limit(300)
            )
        ).all()
    )
    latest_deliverable_by_task: dict[str, dict] = {}
    for deliv in deliverables:
        t_id = run_id_to_task_id.get(deliv.run_id)
        if t_id is None:
            continue
        key = str(t_id)
        if key not in latest_deliverable_by_task:
            latest_deliverable_by_task[key] = {
                "id": str(deliv.id),
                "run_id": str(deliv.run_id),
                "kind": deliv.kind,
                "title": deliv.title,
                "content": deliv.content,
                "content_hash": deliv.content_hash,
                "created_at": deliv.created_at.isoformat() if deliv.created_at else None,
            }

    roles = list(
        (
            await session.scalars(
                select(Role).where(Role.organization_id == organization_id).order_by(Role.name)
            )
        ).all()
    )
    agents = list(
        (
            await session.scalars(
                select(AgentInstance)
                .where(AgentInstance.organization_id == organization_id)
                .order_by(AgentInstance.display_name)
            )
        ).all()
    )

    from orgos_api.planning_schemas import PlanProposalRead
    from orgos_api.schemas import AgentRead, GoalRead, RoleRead, TaskRead

    return {
        "goals": [GoalRead.model_validate(g).model_dump(mode="json") for g in goals],
        "plans": [PlanProposalRead.model_validate(p).model_dump(mode="json") for p in plans],
        "tasks": [TaskRead.model_validate(t).model_dump(mode="json") for t in tasks],
        "dependencies_by_task": deps_by_task,
        "latest_runs_by_task": latest_run_by_task,
        "latest_deliverables_by_task": latest_deliverable_by_task,
        "roles": [RoleRead.model_validate(r).model_dump(mode="json") for r in roles],
        "agents": [AgentRead.model_validate(a).model_dump(mode="json") for a in agents],
    }
