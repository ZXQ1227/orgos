import re
from uuid import UUID, uuid4

from fastapi import HTTPException
from orgos_domain.tasks import Task as TaskRecord
from orgos_domain.tasks import TaskStatus, transition
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from orgos_api.api_authorization import current_actor_context, require_current_agent_scope
from orgos_api.models import AgentInstance, AuditEvent, Department, Goal, Organization, Role, Task


def slugify_identifier(name: str, *, prefix: str, sep: str = "-", max_len: int = 80) -> str:
    """Derive a clean lowercase ASCII slug/code from any display name."""
    raw = re.sub(r"[^a-z0-9]+", sep, name.lower()).strip(sep)
    suffix = uuid4().hex[:6]
    if not raw:
        return f"{prefix}{sep}{suffix}"[:max_len]
    trimmed = raw[: max_len - len(suffix) - 1].rstrip(sep)
    return f"{trimmed}{sep}{suffix}" if trimmed else f"{prefix}{sep}{suffix}"


async def require_organization(session: AsyncSession, organization_id: UUID) -> Organization:
    organization = await session.get(Organization, organization_id)
    if organization is None:
        raise HTTPException(status_code=404, detail="Organization not found")
    return organization


async def audit(
    session: AsyncSession,
    organization_id: UUID,
    action: str,
    aggregate_type: str,
    aggregate_id: UUID,
    payload: dict | None = None,
    actor_id: str | None = None,
) -> None:
    actor = current_actor_context.get()
    resolved_actor_id = actor_id or (actor["sub"] if actor else "system:unknown")
    actor_type = actor.get("actor_type", "human") if actor else "system"
    session.add(
        AuditEvent(
            organization_id=organization_id,
            actor_type=actor_type,
            actor_id=resolved_actor_id,
            action=action,
            aggregate_type=aggregate_type,
            aggregate_id=aggregate_id,
            payload=payload or {},
        )
    )


async def validate_role(
    session: AsyncSession, organization_id: UUID, role_id: UUID | None
) -> None:
    if role_id is None:
        return
    role = await session.scalar(
        select(Role).where(Role.id == role_id, Role.organization_id == organization_id)
    )
    if role is None:
        raise HTTPException(status_code=422, detail="Role must belong to this organization")


async def validate_agent(
    session: AsyncSession, organization_id: UUID, agent_id: UUID | None
) -> None:
    if agent_id is None:
        return
    agent = await session.scalar(
        select(AgentInstance).where(
            AgentInstance.id == agent_id, AgentInstance.organization_id == organization_id
        )
    )
    if agent is None:
        raise HTTPException(status_code=422, detail="Agent must belong to this organization")


async def create_department(
    session: AsyncSession, organization_id: UUID, data: dict
) -> Department:
    await require_organization(session, organization_id)
    payload = dict(data)
    if not payload.get("slug"):
        payload["slug"] = slugify_identifier(payload["name"], prefix="dept", sep="-")
    parent_id = payload.get("parent_id")
    if parent_id:
        parent = await session.scalar(
            select(Department).where(
                Department.id == parent_id, Department.organization_id == organization_id
            )
        )
        if parent is None:
            raise HTTPException(status_code=422, detail="Parent department is outside organization")
    item = Department(organization_id=organization_id, **payload)
    session.add(item)
    await session.flush()
    await audit(session, organization_id, "department.created", "department", item.id)
    return item


async def create_role(session: AsyncSession, organization_id: UUID, data: dict) -> Role:
    await require_organization(session, organization_id)
    payload = dict(data)
    if not payload.get("code"):
        payload["code"] = slugify_identifier(payload["name"], prefix="role", sep="_")
    department_id = payload.get("department_id")
    if department_id:
        department = await session.scalar(
            select(Department).where(
                Department.id == department_id, Department.organization_id == organization_id
            )
        )
        if department is None:
            raise HTTPException(status_code=422, detail="Department is outside organization")
    item = Role(organization_id=organization_id, **payload)
    session.add(item)
    await session.flush()
    await audit(session, organization_id, "role.created", "role", item.id)
    return item


async def create_agent(session: AsyncSession, organization_id: UUID, data: dict) -> AgentInstance:
    await require_organization(session, organization_id)
    await validate_role(session, organization_id, data["role_id"])
    item = AgentInstance(organization_id=organization_id, **data)
    session.add(item)
    await session.flush()
    await audit(session, organization_id, "agent.created", "agent_instance", item.id)
    return item


async def create_goal(session: AsyncSession, organization_id: UUID, data: dict) -> Goal:
    await require_organization(session, organization_id)
    payload = dict(data)
    if not (payload.get("description") or "").strip():
        payload["description"] = payload["title"]
    item = Goal(organization_id=organization_id, **payload)
    session.add(item)
    await session.flush()
    await audit(session, organization_id, "goal.created", "goal", item.id)
    return item


async def create_task(session: AsyncSession, organization_id: UUID, data: dict) -> Task:
    await require_organization(session, organization_id)
    payload = dict(data)
    cleaned_criteria = [
        str(c).strip() for c in (payload.get("acceptance_criteria") or []) if str(c).strip()
    ]
    if not cleaned_criteria:
        cleaned_criteria = [f"完成「{payload['title'][:80]}」并产出结构化可核验交付物"]
    payload["acceptance_criteria"] = cleaned_criteria
    await validate_role(session, organization_id, payload.get("owner_role_id"))
    if payload.get("owner_agent_id") is not None:
        require_current_agent_scope(str(payload["owner_agent_id"]))
    await validate_agent(session, organization_id, payload.get("owner_agent_id"))
    if payload.get("goal_id"):
        goal = await session.scalar(
            select(Goal).where(
                Goal.id == payload["goal_id"], Goal.organization_id == organization_id
            )
        )
        if goal is None:
            raise HTTPException(status_code=422, detail="Goal is outside organization")
    if payload.get("parent_task_id"):
        parent = await session.scalar(
            select(Task).where(
                Task.id == payload["parent_task_id"], Task.organization_id == organization_id
            )
        )
        if parent is None:
            raise HTTPException(status_code=422, detail="Parent task is outside organization")
    if payload.get("owner_role_id") and payload.get("owner_agent_id"):
        agent = await session.get(AgentInstance, payload["owner_agent_id"])
        if agent.role_id != payload["owner_role_id"]:
            raise HTTPException(status_code=422, detail="Agent does not hold the assigned role")
    item = Task(organization_id=organization_id, **payload)
    session.add(item)
    await session.flush()
    await audit(session, organization_id, "task.created", "task", item.id)
    return item


async def transition_task(
    session: AsyncSession, organization_id: UUID, task_id: UUID, target: str,
    expected_status: str | None = None,
) -> Task:
    item = await session.scalar(
        select(Task).where(Task.id == task_id, Task.organization_id == organization_id).with_for_update()
    )
    if item is None:
        raise HTTPException(status_code=404, detail="Task not found")
    if expected_status is not None and item.status != expected_status:
        raise HTTPException(
            status_code=409,
            detail=f"Task status changed: expected {expected_status}, found {item.status}",
        )
    if item.owner_agent_id is not None:
        require_current_agent_scope(str(item.owner_agent_id))
    try:
        updated = transition(
            TaskRecord(item.id, item.title, TaskStatus(item.status)), TaskStatus(target)
        )
    except (ValueError, KeyError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if updated.status == TaskStatus.RUNNING and not (item.owner_role_id or item.owner_agent_id):
        raise HTTPException(status_code=422, detail="A running task must have an accountable owner")
    if updated.status == TaskStatus.DONE and not item.acceptance_criteria:
        raise HTTPException(status_code=422, detail="A task requires acceptance criteria")
    previous = item.status
    item.status = updated.status.value
    if updated.status in {TaskStatus.RUNNING, TaskStatus.DONE, TaskStatus.REVIEW, TaskStatus.CANCELLED}:
        item.attention_reason = None
    await audit(
        session,
        organization_id,
        "task.status_changed",
        "task",
        item.id,
        {"from": previous, "to": item.status},
    )
    await session.flush()
    if updated.status == TaskStatus.DONE:
        from orgos_api.task_orchestrator import wake_dependent_tasks

        await wake_dependent_tasks(session, organization_id, item.id)
    return item


async def ensure_dependency_is_acyclic(
    session: AsyncSession, task_id: UUID, depends_on_id: UUID
) -> None:
    result = await session.execute(
        text(
            """
            WITH RECURSIVE prerequisites(task_id) AS (
                SELECT :start_id
                UNION
                SELECT dependency.depends_on_task_id
                FROM task_dependencies AS dependency
                JOIN prerequisites AS current ON dependency.task_id = current.task_id
            )
            SELECT 1 FROM prerequisites WHERE task_id = :target_id LIMIT 1
            """
        ),
        {"start_id": depends_on_id, "target_id": task_id},
    )
    if result.scalar_one_or_none() is not None:
        raise HTTPException(status_code=422, detail="Task dependency would create a cycle")
