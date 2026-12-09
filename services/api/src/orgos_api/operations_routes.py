from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from orgos_api.api_authorization import current_actor_context
from orgos_api.dependencies import get_session
from orgos_api.models import (
    AgentRun,
    AgentToolCall,
    AssignmentProposal,
    PlanProposal,
    Task,
    ToolRecoveryCase,
)
from orgos_api.services import require_organization

router = APIRouter(
    prefix="/api/v1/organizations/{organization_id}/operations",
    tags=["operations-inbox"],
)

TERMINAL_RUN_STATUSES = ("completed", "failed", "cancelled")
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
) -> dict:
    return {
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


@router.get("/inbox")
async def get_operations_inbox(
    organization_id: UUID,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=10000),
    category: str | None = Query(default=None, pattern=r"^(approval|dispatch|task|execution|recovery|cost)$"),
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
            title=proposal.title, description="AI 计划等待人工审批",
            occurred_at=proposal.updated_at or proposal.created_at,
            organization_id=organization_id, reference_id=proposal.id,
            status=proposal.status,
            href=f"/planning?orgId={organization_id}&proposalId={proposal.id}",
            action_label="审阅计划",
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

    # Bound each task state independently so a large backlog cannot hide
    # blocked, failed, or review work from the attention queue.
    for task_status in ("blocked", "failed", "review", "backlog"):
        task_query = select(Task).where(
            Task.organization_id == organization_id,
            Task.status == task_status,
        )
        if task_status == "backlog":
            has_pending_proposal = exists(
                select(AssignmentProposal.id).where(
                    AssignmentProposal.organization_id == organization_id,
                    AssignmentProposal.task_id == Task.id,
                    AssignmentProposal.status == "pending",
                )
            )
            task_query = task_query.where(
                Task.owner_agent_id.is_(None),
                ~has_pending_proposal,
            )
        task_result = await session.scalars(
            task_query.order_by(Task.updated_at.desc(), Task.id.desc()).limit(SOURCE_LIMIT)
        )
        task_rows = task_result.all()
        if len(task_rows) == SOURCE_LIMIT:
            truncated_sources.append(f"tasks_{task_status}")
        for task in task_rows:
            if task_status == "backlog":
                if not can("dispatch.recommend"):
                    continue
                items.append(_item(
                    kind="unassigned_task", category="dispatch", priority="normal",
                    title=task.title, description="任务尚未分派负责人 Agent",
                    occurred_at=task.updated_at, organization_id=organization_id,
                    task_id=task.id, status=task.status,
                    href=f"/tasks?orgId={organization_id}&selected={task.id}",
                    action_label="开始分派",
                ))
            elif task_status == "review":
                items.append(_item(
                    kind="review_task", category="task", priority="high",
                    title=task.title, description="交付物等待人工验收",
                    occurred_at=task.updated_at, organization_id=organization_id,
                    task_id=task.id, status=task.status,
                    href=f"/tasks?orgId={organization_id}&status=review&selected={task.id}",
                    action_label="验收交付物",
                ))
            else:
                is_blocked = task_status == "blocked"
                description = (
                    "任务处于阻塞状态，需要排除阻塞"
                    if is_blocked
                    else "任务已失败，需要检查原因并决定后续处理"
                )
                items.append(_item(
                    kind="blocked_task" if is_blocked else "failed_task",
                    category="task", priority="high",
                    title=task.title,
                    description=description,
                    occurred_at=task.updated_at, organization_id=organization_id,
                    task_id=task.id, status=task.status,
                    href=f"/tasks?orgId={organization_id}&status={task.status}&selected={task.id}",
                    action_label="查看任务",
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

    unpriced = await session.execute(
        select(AgentRun, Task)
        .join(Task, Task.id == AgentRun.task_id)
        .where(
            AgentRun.organization_id == organization_id,
            Task.organization_id == organization_id,
            AgentRun.status.in_(TERMINAL_RUN_STATUSES),
            AgentRun.attempt_count > 0,
            AgentRun.cost_status == "unpriced",
        )
        .order_by(AgentRun.updated_at.desc(), AgentRun.id.desc())
        .limit(SOURCE_LIMIT)
    )
    unpriced_rows = unpriced.all()
    if len(unpriced_rows) == SOURCE_LIMIT:
        truncated_sources.append("unpriced_runs")
    for run, task in unpriced_rows:
        items.append(_item(
            kind="unpriced_usage", category="cost", priority="low",
            title=task.title, description="执行已结束，但成本尚未完成计价",
            occurred_at=run.updated_at or run.created_at,
            organization_id=organization_id, task_id=task.id,
            run_id=run.id, reference_id=run.id, status=run.cost_status,
            href=f"/execution?orgId={organization_id}&taskId={task.id}&runId={run.id}",
            action_label="查看成本",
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
            for key in ("approval", "dispatch", "task", "execution", "recovery", "cost")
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
