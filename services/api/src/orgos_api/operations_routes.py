from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from orgos_api.api_authorization import current_actor_context
from orgos_api.dependencies import get_session
from orgos_api.models import (
    AgentRun,
    AgentToolCall,
    AssignmentProposal,
    PlanProposal,
    SkillCandidate,
    SkillCandidateEvaluation,
    SkillCandidateRevision,
    Task,
    ToolRecoveryCase,
)
from orgos_api.services import require_organization
from orgos_api.skill_release_governance_service import get_release_lifecycle_state
from orgos_api.skill_release_models import SkillRelease

router = APIRouter(
    prefix="/api/v1/organizations/{organization_id}/operations",
    tags=["operations-inbox"],
)

SOURCE_LIMIT = 250


def _item(
    *,
    kind: str,
    category: str,
    priority: str,
    title: str,
    description: str,
    occurred_at: datetime,
    organization_id: UUID,
    task_id: UUID | None = None,
    run_id: UUID | None = None,
    reference_id: UUID | None = None,
    status: str | None = None,
    href: str,
    action_label: str,
    content_hash: str | None = None,
) -> dict:
    payload = {
        "id": f"{kind}:{reference_id or task_id}",
        "kind": kind,
        "category": category,
        "priority": priority,
        "title": title,
        "description": description,
        "occurred_at": occurred_at,
        "status": status,
        "task_id": str(task_id) if task_id else None,
        "run_id": str(run_id) if run_id else None,
        "reference_id": str(reference_id) if reference_id else None,
        "href": href,
        "action_label": action_label,
    }
    if content_hash is not None:
        payload["content_hash"] = content_hash
    return payload


@router.get("/inbox")
async def get_operations_inbox(
    organization_id: UUID,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=10000),
    category: str | None = Query(default=None, pattern=r"^(approval|dispatch|task|execution|recovery)$"),
    priority: str | None = Query(default=None, pattern=r"^(critical|high|normal|low)$"),
    session: AsyncSession = Depends(get_session),
) -> dict:
    await require_organization(session, organization_id)
    actor = current_actor_context.get() or {}
    permissions = set(actor.get("permissions", []))
    is_admin = "*" in permissions or "org.admin" in permissions

    def can(permission: str) -> bool:
        return is_admin or permission in permissions

    items: list[dict] = []
    truncated_sources: list[str] = []

    plans = await session.scalars(
        select(PlanProposal)
        .where(
            PlanProposal.organization_id == organization_id,
            PlanProposal.status == "pending_approval",
        )
        .order_by(PlanProposal.created_at.desc(), PlanProposal.id.desc())
        .limit(SOURCE_LIMIT)
    )
    plans_rows = plans.all()
    if len(plans_rows) == SOURCE_LIMIT:
        truncated_sources.append("plan_approvals")
    for proposal in plans_rows if can("planning.approve") else []:
        items.append(_item(
            kind="plan_approval", category="approval", priority="high",
            title=proposal.title, description="AI 计划等待确认开跑",
            occurred_at=proposal.updated_at or proposal.created_at,
            organization_id=organization_id, reference_id=proposal.id,
            status=proposal.status,
            href=f"/?orgId={organization_id}&goalId={proposal.goal_id}",
            action_label="确认并执行",
            content_hash=proposal.content_hash,
        ))

    proposals = await session.execute(
        select(AssignmentProposal, Task)
        .join(Task, Task.id == AssignmentProposal.task_id)
        .where(
            AssignmentProposal.organization_id == organization_id,
            Task.organization_id == organization_id,
            AssignmentProposal.status == "pending",
        )
        .order_by(AssignmentProposal.updated_at.desc(), AssignmentProposal.id.desc())
        .limit(SOURCE_LIMIT)
    )
    proposals_rows = proposals.all()
    if len(proposals_rows) == SOURCE_LIMIT:
        truncated_sources.append("dispatch_proposals")
    for proposal, task in proposals_rows:
        if not can("dispatch.approve"):
            continue
        items.append(_item(
            kind="dispatch_approval", category="dispatch", priority="high",
            title=task.title, description="Agent 分派建议等待人工确认",
            occurred_at=proposal.updated_at or proposal.created_at,
            organization_id=organization_id, task_id=task.id,
            reference_id=proposal.id, status=proposal.status,
            href=f"/tasks?orgId={organization_id}&selected={task.id}",
            action_label="确认分派",
        ))

    # Bound each actionable task state independently so a large queue cannot hide
    # needs_attention or review work from the attention queue.
    for task_status in ("needs_attention", "review"):
        task_query = select(Task).where(
            Task.organization_id == organization_id,
            Task.status == task_status,
        )
        task_result = await session.scalars(
            task_query.order_by(Task.updated_at.desc(), Task.id.desc()).limit(SOURCE_LIMIT)
        )
        task_rows = task_result.all()
        if len(task_rows) == SOURCE_LIMIT:
            truncated_sources.append(f"tasks_{task_status}")
        for task in task_rows:
            if task_status == "review":
                items.append(_item(
                    kind="review_task", category="task", priority="high",
                    title=task.title, description="交付物与沉淀能力等待人工验收",
                    occurred_at=task.updated_at, organization_id=organization_id,
                    task_id=task.id, status=task.status,
                    href=f"/tasks?orgId={organization_id}&status=review&selected={task.id}",
                    action_label="验收交付物",
                ))
            else:
                reason = task.attention_reason or "需要人工确认或处理异常"
                items.append(_item(
                    kind="attention_task",
                    category="task",
                    priority="normal" if reason == "legacy_unstarted" else "high",
                    title=task.title,
                    description=f"任务待介入：{reason}",
                    occurred_at=task.updated_at, organization_id=organization_id,
                    task_id=task.id, status=task.status,
                    href=f"/tasks?orgId={organization_id}&status=needs_attention&selected={task.id}",
                    action_label="立即处理",
                ))

    runs = await session.execute(
        select(AgentRun, Task)
        .join(Task, Task.id == AgentRun.task_id)
        .where(
            AgentRun.organization_id == organization_id,
            Task.organization_id == organization_id,
            AgentRun.status.in_(("awaiting_approval", "failed")),
        )
        .order_by(AgentRun.updated_at.desc(), AgentRun.id.desc())
        .limit(SOURCE_LIMIT)
    )
    runs_rows = runs.all()
    if len(runs_rows) == SOURCE_LIMIT:
        truncated_sources.append("execution_runs")
    for run, task in runs_rows:
        awaiting = run.status == "awaiting_approval"
        if awaiting and not can("execution.approve"):
            continue
        description = (
            "执行请求等待审批"
            if awaiting
            else f"Agent 执行失败：{run.error_code or '原因待检查'}"
        )
        items.append(_item(
            kind="execution_approval" if awaiting else "failed_run",
            category="approval" if awaiting else "execution",
            priority="high",
            title=task.title,
            description=description,
            occurred_at=run.updated_at or run.created_at,
            organization_id=organization_id, task_id=task.id,
            run_id=run.id, reference_id=run.id, status=run.status,
            href=f"/execution?orgId={organization_id}&taskId={task.id}&runId={run.id}",
            action_label="处理审批" if awaiting else "检查执行",
        ))

    tool_calls = await session.execute(
        select(AgentToolCall, AgentRun, Task)
        .join(AgentRun, AgentRun.id == AgentToolCall.run_id)
        .join(Task, Task.id == AgentRun.task_id)
        .where(
            AgentToolCall.organization_id == organization_id,
            AgentRun.organization_id == organization_id,
            Task.organization_id == organization_id,
            AgentToolCall.status == "awaiting_approval",
        )
        .order_by(AgentToolCall.created_at.desc(), AgentToolCall.id.desc())
        .limit(SOURCE_LIMIT)
    )
    tool_calls_rows = tool_calls.all()
    if len(tool_calls_rows) == SOURCE_LIMIT:
        truncated_sources.append("tool_calls")
    for call, run, task in tool_calls_rows:
        if not can("tool.approve"):
            continue
        if call.risk_level in {"high", "critical"} and not can("tool.approve.high"):
            continue
        items.append(_item(
            kind="tool_approval",
            category="approval",
            priority=(
                "critical" if call.risk_level in {"high", "critical"} else "high"
            ),
            title=f"{task.title} · {call.tool_code}",
            description=f"工具调用等待审批，风险等级：{call.risk_level}",
            occurred_at=call.created_at, organization_id=organization_id,
            task_id=task.id, run_id=run.id, reference_id=call.id, status=call.status,
            href=f"/execution?orgId={organization_id}&taskId={task.id}&runId={run.id}",
            action_label="审阅工具调用",
        ))

    recoveries = await session.execute(
        select(ToolRecoveryCase, AgentToolCall, AgentRun, Task)
        .join(AgentToolCall, AgentToolCall.id == ToolRecoveryCase.tool_call_id)
        .join(AgentRun, AgentRun.id == AgentToolCall.run_id)
        .join(Task, Task.id == AgentRun.task_id)
        .where(
            ToolRecoveryCase.organization_id == organization_id,
            AgentToolCall.organization_id == organization_id,
            AgentRun.organization_id == organization_id,
            Task.organization_id == organization_id,
            ToolRecoveryCase.status == "open",
        )
        .order_by(ToolRecoveryCase.opened_at.desc(), ToolRecoveryCase.id.desc())
        .limit(SOURCE_LIMIT)
    )
    recoveries_rows = recoveries.all()
    if len(recoveries_rows) == SOURCE_LIMIT:
        truncated_sources.append("recovery_cases")
    for case, call, run, task in recoveries_rows:
        if not can("tool.recovery.read"):
            continue
        items.append(_item(
            kind="recovery_required", category="recovery", priority="critical",
            title=f"{task.title} · {call.tool_code}",
            description=f"工具结果需要核实（恢复轮次 {case.episode}）",
            occurred_at=case.opened_at, organization_id=organization_id,
            task_id=task.id, run_id=run.id, reference_id=case.id,
            status=case.status,
            href=f"/execution?orgId={organization_id}&tab=recovery&recoveryCaseId={case.id}",
            action_label="处理恢复",
        ))

    if can("skill_release.publish"):
        passed_evals = (
            await session.execute(
                select(SkillCandidate, SkillCandidateEvaluation)
                .join(
                    SkillCandidateEvaluation,
                    (SkillCandidateEvaluation.candidate_id == SkillCandidate.id)
                    & (
                        SkillCandidateEvaluation.candidate_revision
                        == SkillCandidate.current_revision
                    ),
                )
                .where(
                    SkillCandidate.organization_id == organization_id,
                    SkillCandidate.status == "approved_for_evaluation",
                    SkillCandidateEvaluation.organization_id == organization_id,
                    SkillCandidateEvaluation.status == "passed",
                )
                .order_by(SkillCandidateEvaluation.completed_at.desc())
                .limit(50)
            )
        ).all()
        seen_candidates: set[UUID] = set()
        for cand, ev in passed_evals:
            if cand.id in seen_candidates:
                continue
            seen_candidates.add(cand.id)
            rel = await session.scalar(
                select(SkillRelease)
                .where(
                    SkillRelease.organization_id == organization_id,
                    SkillRelease.candidate_id == cand.id,
                )
                .order_by(SkillRelease.created_at.desc())
                .limit(1)
            )
            if rel is not None:
                rel_state = await get_release_lifecycle_state(session, organization_id, rel.id)
                if rel_state == "published":
                    continue
            rev = await session.scalar(
                select(SkillCandidateRevision).where(
                    SkillCandidateRevision.candidate_id == cand.id,
                    SkillCandidateRevision.revision == cand.current_revision,
                )
            )
            skill_name = (
                str((rev.proposal_json or {}).get("display_name") or "新沉淀技能")
                if rev
                else "新沉淀技能"
            )
            items.append(_item(
                kind="skill_ready_to_enable",
                category="approval",
                priority="normal",
                title=skill_name,
                description="后台沙箱评估已通过并生成不可变报告，可一键启用为组织技能",
                occurred_at=ev.completed_at or ev.created_at,
                organization_id=organization_id,
                reference_id=cand.id,
                status="ready_to_enable",
                href=f"/team?orgId={organization_id}&tab=skills",
                action_label="一键启用技能",
            ))

    items.sort(
        key=lambda item: (
            {"critical": 0, "high": 1, "normal": 2, "low": 3}[item["priority"]],
            -item["occurred_at"].timestamp(),
            item["kind"],
            item["id"],
        )
    )
    summary = {
        "total": len(items),
        "critical": sum(item["priority"] == "critical" for item in items),
        "high": sum(item["priority"] == "high" for item in items),
        "normal": sum(item["priority"] == "normal" for item in items),
        "low": sum(item["priority"] == "low" for item in items),
        "by_category": {
            key: sum(item["category"] == key for item in items)
            for key in ("approval", "dispatch", "task", "execution", "recovery")
        },
        "is_complete": not truncated_sources,
        "truncated_sources": truncated_sources,
    }
    filtered = [
        item for item in items
        if (category is None or item["category"] == category)
        and (priority is None or item["priority"] == priority)
    ]
    page = filtered[offset : offset + limit]
    return {
        "items": page,
        "summary": summary,
        "total": len(filtered),
        "limit": limit,
        "offset": offset,
        "has_more": len(filtered) > offset + limit,
    }
