from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from orgos_api.api_authorization import current_actor_agent_ids, current_actor_context
from orgos_api.dependencies import get_session
from orgos_api.models import (
    AgentInstance,
    AgentRun,
    AgentRunDeliverable,
    AgentRunEvent,
    AgentToolCall,
    AssignmentProposal,
    AuditEvent,
    Department,
    Goal,
    Organization,
    Role,
    Task,
    TaskDependency,
    ToolRecoveryCase,
    ToolRecoveryEvent,
)
from orgos_api.schemas import (
    AgentCreate,
    AgentRead,
    AuditEventRead,
    DepartmentCreate,
    DepartmentRead,
    GoalCreate,
    GoalRead,
    OrganizationCreate,
    OrganizationRead,
    RoleCreate,
    RoleRead,
    TaskAcceptRequest,
    TaskCreate,
    TaskRead,
    TaskRejectRequest,
    TaskTransition,
)
from orgos_api.services import (
    audit,
    create_agent,
    create_department,
    create_goal,
    create_role,
    create_task,
    ensure_dependency_is_acyclic,
    require_organization,
    slugify_identifier,
    transition_task,
)

router = APIRouter(prefix="/api/v1", tags=["organization"])


@router.post("/organizations", response_model=OrganizationRead, status_code=201)
async def create_organization(
    data: OrganizationCreate, session: AsyncSession = Depends(get_session)
) -> Organization:
    payload = data.model_dump()
    if not payload.get("slug"):
        payload["slug"] = slugify_identifier(payload["name"], prefix="org", sep="-")
    item = Organization(**payload)
    session.add(item)
    await session.flush()
    await audit(session, item.id, "organization.created", "organization", item.id)
    await session.commit()
    await session.refresh(item)
    return item


@router.get("/organizations", response_model=list[OrganizationRead])
async def list_organizations(session: AsyncSession = Depends(get_session)) -> list[Organization]:
    actor = current_actor_context.get()
    query = select(Organization).order_by(Organization.created_at.desc())
    if actor is not None and "*" not in actor["org_ids"]:
        scoped_ids = []
        for value in actor["org_ids"]:
            try:
                scoped_ids.append(UUID(value))
            except ValueError:
                continue
        if not scoped_ids:
            return []
        query = query.where(Organization.id.in_(scoped_ids))
    result = await session.scalars(query)
    return list(result.all())


@router.get("/organizations/{organization_id}", response_model=OrganizationRead)
async def get_organization(
    organization_id: UUID, session: AsyncSession = Depends(get_session)
) -> Organization:
    return await require_organization(session, organization_id)


@router.post(
    "/organizations/{organization_id}/departments",
    response_model=DepartmentRead,
    status_code=201,
)
async def post_department(
    organization_id: UUID, data: DepartmentCreate, session: AsyncSession = Depends(get_session)
) -> Department:
    item = await create_department(session, organization_id, data.model_dump())
    await session.commit()
    await session.refresh(item)
    return item


@router.get(
    "/organizations/{organization_id}/departments", response_model=list[DepartmentRead]
)
async def list_departments(
    organization_id: UUID, session: AsyncSession = Depends(get_session)
) -> list[Department]:
    await require_organization(session, organization_id)
    result = await session.scalars(
        select(Department)
        .where(Department.organization_id == organization_id)
        .order_by(Department.name)
    )
    return list(result.all())


@router.post("/organizations/{organization_id}/roles", response_model=RoleRead, status_code=201)
async def post_role(
    organization_id: UUID, data: RoleCreate, session: AsyncSession = Depends(get_session)
) -> Role:
    item = await create_role(session, organization_id, data.model_dump())
    await session.commit()
    await session.refresh(item)
    return item


@router.get("/organizations/{organization_id}/roles", response_model=list[RoleRead])
async def list_roles(
    organization_id: UUID, session: AsyncSession = Depends(get_session)
) -> list[Role]:
    await require_organization(session, organization_id)
    result = await session.scalars(
        select(Role).where(Role.organization_id == organization_id).order_by(Role.name)
    )
    return list(result.all())


@router.post(
    "/organizations/{organization_id}/agents", response_model=AgentRead, status_code=201
)
async def post_agent(
    organization_id: UUID, data: AgentCreate, session: AsyncSession = Depends(get_session)
) -> AgentInstance:
    item = await create_agent(session, organization_id, data.model_dump())
    await session.commit()
    await session.refresh(item)
    return item


@router.get("/organizations/{organization_id}/agents", response_model=list[AgentRead])
async def list_agents(
    organization_id: UUID, session: AsyncSession = Depends(get_session)
) -> list[AgentInstance]:
    await require_organization(session, organization_id)
    query = select(AgentInstance).where(AgentInstance.organization_id == organization_id)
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
        query = query.where(AgentInstance.id.in_(scoped_ids))
    result = await session.scalars(query.order_by(AgentInstance.display_name))
    return list(result.all())


@router.post(
    "/organizations/{organization_id}/goals", response_model=GoalRead, status_code=201
)
async def post_goal(
    organization_id: UUID, data: GoalCreate, session: AsyncSession = Depends(get_session)
) -> Goal:
    item = await create_goal(session, organization_id, data.model_dump())
    await session.commit()
    await session.refresh(item)
    return item


@router.get("/organizations/{organization_id}/goals", response_model=list[GoalRead])
async def list_goals(
    organization_id: UUID, session: AsyncSession = Depends(get_session)
) -> list[Goal]:
    await require_organization(session, organization_id)
    result = await session.scalars(
        select(Goal).where(Goal.organization_id == organization_id).order_by(Goal.created_at)
    )
    return list(result.all())


@router.post(
    "/organizations/{organization_id}/tasks", response_model=TaskRead, status_code=201
)
async def post_task(
    organization_id: UUID, data: TaskCreate, session: AsyncSession = Depends(get_session)
) -> Task:
    from orgos_api.task_orchestrator import orchestrate_task_start

    item = await create_task(session, organization_id, data.model_dump())
    await orchestrate_task_start(session, organization_id, item)
    await session.commit()
    await session.refresh(item)
    return item


@router.get("/organizations/{organization_id}/tasks", response_model=list[TaskRead])
async def list_tasks(
    organization_id: UUID, session: AsyncSession = Depends(get_session)
) -> list[Task]:
    await require_organization(session, organization_id)
    result = await session.scalars(
        select(Task).where(Task.organization_id == organization_id).order_by(Task.created_at)
    )
    return list(result.all())


@router.get("/organizations/{organization_id}/tasks/{task_id}/timeline")
async def get_task_timeline(
    organization_id: UUID,
    task_id: UUID,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=10000),
    session: AsyncSession = Depends(get_session),
) -> dict:
    await require_organization(session, organization_id)
    task = await session.scalar(
        select(Task).where(Task.id == task_id, Task.organization_id == organization_id)
    )
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")

    window_end = offset + limit + 1
    timeline: list[dict] = []
    audits = await session.scalars(
        select(AuditEvent)
        .where(
            AuditEvent.organization_id == organization_id,
            AuditEvent.aggregate_type == "task",
            AuditEvent.aggregate_id == task_id,
        )
        .order_by(AuditEvent.occurred_at.desc(), AuditEvent.id.desc())
        .limit(window_end)
    )
    for event in audits.all():
        payload = event.payload or {}
        timeline.append({
            "id": str(event.id), "type": "audit", "event": event.action,
            "occurred_at": event.occurred_at, "actor_type": event.actor_type,
            "actor_id": event.actor_id, "task_id": str(task_id),
            "from_status": payload.get("from"), "to_status": payload.get("to"),
            "reference_id": payload.get("run_id") or payload.get("proposal_id"),
        })

    proposals = await session.scalars(
        select(AssignmentProposal)
        .where(
            AssignmentProposal.organization_id == organization_id,
            AssignmentProposal.task_id == task_id,
        )
        .order_by(AssignmentProposal.updated_at.desc(), AssignmentProposal.id.desc())
        .limit(window_end)
    )
    for item in proposals.all():
        timeline.append({
            "id": str(item.id), "type": "dispatch", "event": "dispatch." + item.status,
            "occurred_at": item.updated_at or item.created_at, "actor_type": "system",
            "actor_id": "orgos:dispatcher", "task_id": str(task_id),
            "reference_id": str(item.id), "status": item.status,
        })

    runs = await session.scalars(
        select(AgentRun)
        .where(AgentRun.organization_id == organization_id, AgentRun.task_id == task_id)
        .order_by(
            func.coalesce(AgentRun.completed_at, AgentRun.started_at, AgentRun.created_at).desc(),
            AgentRun.id.desc(),
        )
        .limit(window_end)
    )
    for item in runs.all():
        timeline.append({
            "id": str(item.id), "type": "run", "event": "run." + item.status,
            "occurred_at": item.completed_at or item.started_at or item.created_at,
            "actor_type": "agent", "actor_id": str(item.agent_id), "task_id": str(task_id),
            "reference_id": str(item.id), "status": item.status, "attempt": item.attempt_count,
            "error_code": item.error_code,
        })

    events = await session.scalars(
        select(AgentRunEvent)
        .join(AgentRun, AgentRunEvent.run_id == AgentRun.id)
        .where(
            AgentRunEvent.organization_id == organization_id,
            AgentRun.organization_id == organization_id,
            AgentRun.task_id == task_id,
        )
        .order_by(AgentRunEvent.occurred_at.desc(), AgentRunEvent.id.desc())
        .limit(window_end)
    )
    for item in events.all():
        payload = item.payload or {}
        timeline.append({
            "id": str(item.id), "type": "run_event", "event": item.event_type,
            "occurred_at": item.occurred_at, "actor_type": "agent", "actor_id": "runtime",
            "task_id": str(task_id), "reference_id": str(item.run_id),
            "evidence_hash": payload.get("deliverable_hash") or payload.get("output_hash"),
        })

    deliverables = await session.scalars(
        select(AgentRunDeliverable)
        .join(AgentRun, AgentRunDeliverable.run_id == AgentRun.id)
        .where(
            AgentRunDeliverable.organization_id == organization_id,
            AgentRun.organization_id == organization_id,
            AgentRun.task_id == task_id,
        )
        .order_by(AgentRunDeliverable.created_at.desc(), AgentRunDeliverable.id.desc())
        .limit(window_end)
    )
    for item in deliverables.all():
        timeline.append({
            "id": str(item.id), "type": "deliverable", "event": "deliverable.created",
            "occurred_at": item.created_at, "actor_type": "agent", "actor_id": "runtime",
            "task_id": str(task_id), "reference_id": str(item.run_id),
            "status": item.kind, "title": item.title, "evidence_hash": item.content_hash,
        })

    calls = await session.scalars(
        select(AgentToolCall)
        .join(AgentRun, AgentToolCall.run_id == AgentRun.id)
        .where(
            AgentToolCall.organization_id == organization_id,
            AgentRun.organization_id == organization_id,
            AgentRun.task_id == task_id,
        )
        .order_by(
            func.coalesce(
                AgentToolCall.completed_at, AgentToolCall.started_at, AgentToolCall.created_at
            ).desc(),
            AgentToolCall.id.desc(),
        )
        .limit(window_end)
    )
    for item in calls.all():
        timeline.append({
            "id": str(item.id), "type": "tool_call", "event": "tool." + item.status,
            "occurred_at": item.completed_at or item.started_at or item.created_at,
            "actor_type": "agent", "actor_id": str(item.agent_id), "task_id": str(task_id),
            "reference_id": str(item.run_id), "status": item.status,
            "tool_code": item.tool_code, "error_code": item.error_code,
            "evidence_hash": item.output_hash or item.input_hash,
        })

    cases = await session.scalars(
        select(ToolRecoveryCase)
        .join(AgentToolCall, ToolRecoveryCase.tool_call_id == AgentToolCall.id)
        .join(AgentRun, AgentToolCall.run_id == AgentRun.id)
        .where(
            ToolRecoveryCase.organization_id == organization_id,
            AgentToolCall.organization_id == organization_id,
            AgentRun.organization_id == organization_id,
            AgentRun.task_id == task_id,
        )
        .order_by(
            func.coalesce(ToolRecoveryCase.resolved_at, ToolRecoveryCase.opened_at).desc(),
            ToolRecoveryCase.id.desc(),
        )
        .limit(window_end)
    )
    for item in cases.all():
        timeline.append({
            "id": str(item.id), "type": "recovery", "event": "recovery." + item.status,
            "occurred_at": item.resolved_at or item.opened_at, "actor_type": "operator",
            "actor_id": item.resolved_by or "system", "task_id": str(task_id),
            "reference_id": str(item.tool_call_id), "status": item.status,
            "episode": item.episode,
        })

    recovery_events = await session.scalars(
        select(ToolRecoveryEvent)
        .join(ToolRecoveryCase, ToolRecoveryEvent.case_id == ToolRecoveryCase.id)
        .join(AgentToolCall, ToolRecoveryCase.tool_call_id == AgentToolCall.id)
        .join(AgentRun, AgentToolCall.run_id == AgentRun.id)
        .where(
            ToolRecoveryEvent.organization_id == organization_id,
            ToolRecoveryCase.organization_id == organization_id,
            AgentToolCall.organization_id == organization_id,
            AgentRun.organization_id == organization_id,
            AgentRun.task_id == task_id,
        )
        .order_by(ToolRecoveryEvent.occurred_at.desc(), ToolRecoveryEvent.id.desc())
        .limit(window_end)
    )
    for item in recovery_events.all():
        timeline.append({
            "id": str(item.id), "type": "recovery_event",
            "event": "recovery." + item.event_type, "occurred_at": item.occurred_at,
            "actor_type": "operator", "actor_id": item.actor_id,
            "task_id": str(task_id), "reference_id": str(item.case_id),
            "evidence_hash": item.event_hash,
        })

    timeline.sort(
        key=lambda item: (item["occurred_at"].timestamp(), item["type"], item["id"]),
        reverse=True,
    )
    page = timeline[offset : offset + limit]
    return {
        "items": page,
        "limit": limit,
        "offset": offset,
        "has_more": len(timeline) > offset + limit,
    }

@router.post(
    "/organizations/{organization_id}/tasks/{task_id}/transitions",
    response_model=TaskRead,
)
async def post_task_transition(
    organization_id: UUID,
    task_id: UUID,
    data: TaskTransition,
    session: AsyncSession = Depends(get_session),
) -> Task:
    item = await transition_task(session, organization_id, task_id, data.target_status, data.expected_status)
    await session.commit()
    await session.refresh(item)
    return item


@router.post(
    "/organizations/{organization_id}/tasks/{task_id}/dependencies/{depends_on_id}",
    status_code=201,
)
async def post_task_dependency(
    organization_id: UUID,
    task_id: UUID,
    depends_on_id: UUID,
    session: AsyncSession = Depends(get_session),
) -> dict[str, str]:
    await require_organization(session, organization_id)
    if task_id == depends_on_id:
        raise HTTPException(status_code=422, detail="A task cannot depend on itself")
    ids = {task_id, depends_on_id}
    found = await session.scalars(
        select(Task).where(Task.organization_id == organization_id, Task.id.in_(ids))
    )
    if len(list(found.all())) != 2:
        raise HTTPException(status_code=404, detail="Both tasks must belong to this organization")
    existing = await session.scalar(
        select(TaskDependency).where(
            TaskDependency.task_id == task_id,
            TaskDependency.depends_on_task_id == depends_on_id,
        )
    )
    if existing:
        raise HTTPException(status_code=409, detail="Dependency already exists")
    await ensure_dependency_is_acyclic(session, task_id, depends_on_id)
    session.add(TaskDependency(task_id=task_id, depends_on_task_id=depends_on_id))
    await audit(
        session,
        organization_id,
        "task.dependency_added",
        "task",
        task_id,
        {"depends_on_task_id": str(depends_on_id)},
    )
    await session.commit()
    return {"task_id": str(task_id), "depends_on_task_id": str(depends_on_id)}


@router.get("/organizations/{organization_id}/tasks/{task_id}/review-context")
async def get_task_review_context_route(
    organization_id: UUID,
    task_id: UUID,
    session: AsyncSession = Depends(get_session),
) -> dict:
    from orgos_api.acceptance_service import get_task_review_context

    await require_organization(session, organization_id)
    return await get_task_review_context(session, organization_id, task_id)


@router.post("/organizations/{organization_id}/tasks/{task_id}/accept")
async def post_task_accept(
    organization_id: UUID,
    task_id: UUID,
    data: TaskAcceptRequest,
    session: AsyncSession = Depends(get_session),
) -> dict:
    from orgos_api.acceptance_service import accept_task

    await require_organization(session, organization_id)
    return await accept_task(session, organization_id, task_id, data)


@router.post("/organizations/{organization_id}/tasks/{task_id}/reject")
async def post_task_reject(
    organization_id: UUID,
    task_id: UUID,
    data: TaskRejectRequest,
    session: AsyncSession = Depends(get_session),
) -> dict:
    from orgos_api.acceptance_service import reject_task

    await require_organization(session, organization_id)
    return await reject_task(session, organization_id, task_id, data)


@router.get(
    "/organizations/{organization_id}/audit-events", response_model=list[AuditEventRead]
)
async def list_audit_events(
    organization_id: UUID, session: AsyncSession = Depends(get_session)
) -> list[AuditEvent]:
    await require_organization(session, organization_id)
    result = await session.scalars(
        select(AuditEvent)
        .where(AuditEvent.organization_id == organization_id)
        .order_by(AuditEvent.occurred_at.desc())
        .limit(200)
    )
    return list(result.all())
