from datetime import UTC, datetime
from uuid import UUID

from fastapi import HTTPException
from orgos_domain.dispatch import (
    STRATEGY_VERSION,
    Candidate,
    Capability,
    Requirement,
    rank_candidates,
)
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from orgos_api.api_authorization import (
    current_actor_agent_ids,
    current_actor_identity,
    require_current_agent_scope,
)
from orgos_api.dispatch_schemas import (
    CapabilityUpdate,
    CapabilityVerifyRequest,
    DispatchDecisionRequest,
)
from orgos_api.models import (
    AgentCapability,
    AgentInstance,
    AssignmentProposal,
    AuditEvent,
    Role,
    Task,
)


async def create_capability(
    session: AsyncSession, organization_id: UUID, agent_id: UUID, data: dict
) -> AgentCapability:
    agent = await session.scalar(
        select(AgentInstance).where(
            AgentInstance.id == agent_id, AgentInstance.organization_id == organization_id
        )
    )
    if agent is None:
        raise HTTPException(status_code=404, detail="Agent not found")
    capability = AgentCapability(
        organization_id=organization_id, agent_id=agent_id, **data
    )
    session.add(capability)
    await session.flush()
    session.add(
        AuditEvent(
            organization_id=organization_id,
            actor_type=current_actor_identity()[0],
            actor_id=current_actor_identity()[1],
            action="agent.capability_registered",
            aggregate_type="agent_instance",
            aggregate_id=agent_id,
            payload={"capability": data["code"], "verified": False},
        )
    )
    await session.commit()
    await session.refresh(capability)
    return capability



async def update_capability(
    session: AsyncSession,
    organization_id: UUID,
    capability_id: UUID,
    data: CapabilityUpdate,
) -> AgentCapability:
    capability = await session.scalar(
        select(AgentCapability)
        .where(
            AgentCapability.id == capability_id,
            AgentCapability.organization_id == organization_id,
        )
        .with_for_update()
    )
    if capability is None:
        raise HTTPException(status_code=404, detail="Capability not found")
    before = {
        "proficiency": capability.proficiency,
        "status": capability.status,
        "evidence": capability.evidence,
    }
    evidence_changed = capability.evidence != data.evidence
    proficiency_changed = capability.proficiency != data.proficiency
    if evidence_changed or proficiency_changed:
        capability.verified = False
    capability.proficiency = data.proficiency
    capability.status = data.status
    capability.evidence = data.evidence
    session.add(
        AuditEvent(
            organization_id=organization_id,
            actor_type=current_actor_identity()[0],
            actor_id=current_actor_identity()[1],
            action="agent.capability_updated",
            aggregate_type="agent_instance",
            aggregate_id=capability.agent_id,
            payload={
                "capability_id": str(capability.id),
                "code": capability.code,
                "verification_invalidated": evidence_changed or proficiency_changed,
                "before": before,
                "after": {
                    "proficiency": data.proficiency,
                    "status": data.status,
                    "evidence": data.evidence,
                },
            },
        )
    )
    await session.commit()
    await session.refresh(capability)
    return capability


async def verify_capability(
    session: AsyncSession,
    organization_id: UUID,
    capability_id: UUID,
    data: CapabilityVerifyRequest,
) -> AgentCapability:
    capability = await session.scalar(
        select(AgentCapability)
        .where(
            AgentCapability.id == capability_id,
            AgentCapability.organization_id == organization_id,
        )
        .with_for_update()
    )
    if capability is None:
        raise HTTPException(status_code=404, detail="Capability not found")
    capability.verified = data.verified
    session.add(
        AuditEvent(
            organization_id=organization_id,
            actor_type=current_actor_identity()[0],
            actor_id=current_actor_identity()[1],
            action="agent.capability_verified" if data.verified else "agent.capability_unverified",
            aggregate_type="agent_instance",
            aggregate_id=capability.agent_id,
            payload={
                "capability_id": str(capability.id),
                "code": capability.code,
                "reason": data.reason,
            },
        )
    )
    await session.commit()
    await session.refresh(capability)
    return capability


async def list_capabilities(
    session: AsyncSession, organization_id: UUID, agent_id: UUID
) -> list[AgentCapability]:
    agent = await session.scalar(
        select(AgentInstance).where(
            AgentInstance.id == agent_id, AgentInstance.organization_id == organization_id
        )
    )
    if agent is None:
        raise HTTPException(status_code=404, detail="Agent not found")
    result = await session.scalars(
        select(AgentCapability)
        .where(
            AgentCapability.organization_id == organization_id,
            AgentCapability.agent_id == agent_id,
        )
        .order_by(AgentCapability.code)
    )
    return list(result.all())


async def _candidate_pool(
    session: AsyncSession, organization_id: UUID, task: Task
) -> list[Candidate]:
    query = (
        select(AgentInstance, Role)
        .join(Role, AgentInstance.role_id == Role.id)
        .where(
            AgentInstance.organization_id == organization_id,
        )
        .order_by(AgentInstance.display_name)
    )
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
    rows = (await session.execute(query)).all()
    agent_ids = [agent.id for agent, _ in rows]
    if not agent_ids:
        return []
    capability_rows = await session.scalars(
        select(AgentCapability).where(
            AgentCapability.organization_id == organization_id,
            AgentCapability.agent_id.in_(agent_ids),
        )
    )
    capability_map: dict[UUID, list[Capability]] = {}
    for cap in capability_rows:
        capability_map.setdefault(cap.agent_id, []).append(
            Capability(
                code=cap.code,
                proficiency=cap.proficiency,
                verified=cap.verified,
                active=cap.status == "active",
            )
        )
    load_rows = await session.execute(
        select(Task.owner_agent_id, func.count(Task.id))
        .where(
            Task.organization_id == organization_id,
            Task.owner_agent_id.in_(agent_ids),
            Task.status.in_(["backlog", "ready", "running", "review", "blocked"]),
        )
        .group_by(Task.owner_agent_id)
    )
    loads = {agent_id: count for agent_id, count in load_rows}
    return [
        Candidate(
            agent_id=str(agent.id),
            role_id=str(agent.role_id),
            status=agent.status,
            dispatch_enabled=agent.dispatch_enabled,
            risk_ceiling=role.risk_ceiling,
            max_concurrency=agent.max_concurrency,
            active_load=loads.get(agent.id, 0),
            capabilities=tuple(capability_map.get(agent.id, [])),
            display_name=agent.display_name,
            role_name=role.name,
        )
        for agent, role in rows
    ]


def _requirements(task: Task) -> list[Requirement]:
    requirements: list[Requirement] = []
    for item in task.required_capabilities or []:
        requirements.append(
            Requirement(
                code=item["code"],
                min_proficiency=int(item.get("min_proficiency", 3)),
            )
        )
    return requirements


async def recommend_assignment(
    session: AsyncSession, organization_id: UUID, task_id: UUID
) -> AssignmentProposal:
    task = await session.scalar(
        select(Task)
        .where(Task.id == task_id, Task.organization_id == organization_id)
        .with_for_update()
    )
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")
    if task.status not in {"backlog", "ready"}:
        raise HTTPException(status_code=409, detail="Only unstarted tasks can be assigned")
    if task.owner_agent_id is not None:
        raise HTTPException(status_code=409, detail="Task already has an assigned Agent")
    candidates = await _candidate_pool(session, organization_id, task)
    ranked = rank_candidates(
        candidates,
        _requirements(task),
        required_role_id=str(task.owner_role_id) if task.owner_role_id else None,
        task_risk=task.risk_level,
    )
    candidate_by_id = {candidate.agent_id: candidate for candidate in candidates}
    snapshot = []
    for item in ranked:
        candidate = candidate_by_id[item.agent_id]
        snapshot.append(
            {
                "agent_id": item.agent_id,
                "display_name": candidate.display_name,
                "role_name": candidate.role_name,
                "status": candidate.status,
                "dispatch_enabled": candidate.dispatch_enabled,
                "risk_ceiling": candidate.risk_ceiling,
                "active_load": candidate.active_load,
                "max_concurrency": candidate.max_concurrency,
                "remaining_capacity": max(
                    0, candidate.max_concurrency - candidate.active_load
                ),
                "capabilities": [
                    {
                        "code": cap.code,
                        "proficiency": cap.proficiency,
                        "verified": cap.verified,
                        "active": cap.active,
                    }
                    for cap in candidate.capabilities
                ],
                "eligible": item.eligible,
                "score": item.score,
                "reasons": list(item.reasons),
                "capability_score": item.capability_score,
                "capacity_score": item.capacity_score,
            }
        )
    proposal = AssignmentProposal(
        organization_id=organization_id,
        task_id=task.id,
        status="pending" if any(item.eligible for item in ranked) else "no_candidate",
        strategy_version=STRATEGY_VERSION,
        candidate_snapshot=snapshot,
    )
    session.add(proposal)
    await session.flush()
    session.add(
        AuditEvent(
            organization_id=organization_id,
            actor_type="system",
            actor_id="orgos:dispatcher",
            action="task.assignment_recommended",
            aggregate_type="task",
            aggregate_id=task.id,
            payload={
                "proposal_id": str(proposal.id),
                "eligible_count": sum(item.eligible for item in ranked),
            },
        )
    )
    await session.commit()
    await session.refresh(proposal)
    return proposal


async def latest_assignment_proposal(
    session: AsyncSession, organization_id: UUID, task_id: UUID
) -> AssignmentProposal | None:
    task = await session.scalar(
        select(Task).where(Task.id == task_id, Task.organization_id == organization_id)
    )
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")
    return await session.scalar(
        select(AssignmentProposal)
        .where(
            AssignmentProposal.organization_id == organization_id,
            AssignmentProposal.task_id == task_id,
        )
        .order_by(AssignmentProposal.created_at.desc(), AssignmentProposal.id.desc())
        .limit(1)
    )


async def confirm_assignment(
    session: AsyncSession,
    organization_id: UUID,
    proposal_id: UUID,
    data: DispatchDecisionRequest,
) -> AssignmentProposal:
    require_current_agent_scope(str(data.agent_id))
    proposal = await session.scalar(
        select(AssignmentProposal)
        .where(
            AssignmentProposal.id == proposal_id,
            AssignmentProposal.organization_id == organization_id,
        )
        .with_for_update()
    )
    if proposal is None:
        raise HTTPException(status_code=404, detail="Assignment proposal not found")
    if proposal.status != "pending":
        raise HTTPException(status_code=409, detail="Assignment proposal is no longer pending")
    task = await session.scalar(
        select(Task)
        .where(Task.id == proposal.task_id, Task.organization_id == organization_id)
        .with_for_update()
    )
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")
    if task.status not in {"backlog", "ready"} or task.owner_agent_id is not None:
        raise HTTPException(status_code=409, detail="Task is no longer assignable")

    candidate = next(
        (
            item for item in proposal.candidate_snapshot
            if item["agent_id"] == str(data.agent_id) and item["eligible"]
        ),
        None,
    )
    if candidate is None:
        raise HTTPException(status_code=422, detail="Selected Agent was not eligible in this proposal")
    if candidate["agent_id"] != next(
        (item["agent_id"] for item in proposal.candidate_snapshot if item["eligible"]), None
    ) and not (data.reason and data.reason.strip()):
        raise HTTPException(
            status_code=422,
            detail="A reason is required when overriding the recommended top candidate",
        )

    agent = await session.scalar(
        select(AgentInstance)
        .where(
            AgentInstance.id == data.agent_id,
            AgentInstance.organization_id == organization_id,
        )
        .with_for_update()
    )
    if agent is None:
        raise HTTPException(status_code=404, detail="Agent not found")
    current_candidates = await _candidate_pool(session, organization_id, task)
    ranked = rank_candidates(
        current_candidates,
        _requirements(task),
        required_role_id=str(task.owner_role_id) if task.owner_role_id else None,
        task_risk=task.risk_level,
    )
    current = next((item for item in ranked if item.agent_id == str(data.agent_id)), None)
    if current is None or not current.eligible:
        raise HTTPException(
            status_code=409,
            detail="Selected Agent is no longer eligible. Generate a fresh recommendation.",
        )
    task.owner_agent_id = agent.id
    if task.owner_role_id is None:
        task.owner_role_id = agent.role_id
    task.status = "ready"
    proposal.status = "assigned"
    proposal.selected_agent_id = agent.id
    proposal.decision_reason = data.reason
    proposal.decided_by = current_actor_identity()[1]
    proposal.decided_at = datetime.now(UTC)
    session.add(
        AuditEvent(
            organization_id=organization_id,
            actor_type=current_actor_identity()[0],
            actor_id=current_actor_identity()[1],
            action="task.assignment_confirmed",
            aggregate_type="task",
            aggregate_id=task.id,
            payload={
                "agent_id": str(agent.id),
                "proposal_id": str(proposal.id),
                "strategy_version": proposal.strategy_version,
                "reason": data.reason,
            },
        )
    )
    await session.commit()
    await session.refresh(proposal)
    return proposal
