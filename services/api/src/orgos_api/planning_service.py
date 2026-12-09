import hashlib
import json
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from orgos_api.api_authorization import current_actor_identity
from orgos_api.models import (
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
from orgos_api.planner import generate_goal_plan
from orgos_api.planning_schemas import PlanDraft, PlanReviseRequest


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
