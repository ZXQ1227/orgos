from uuid import NAMESPACE_DNS, UUID, uuid5

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from orgos_api.approval_auth import get_approval_actor, require_scoped_permission
from orgos_api.config import settings
from orgos_api.dependencies import get_session
from orgos_api.models import (
    AgentInstance,
    AgentRun,
    AgentToolCall,
    AgentToolGrant,
    AuditEvent,
    ToolDefinition,
)
from orgos_api.services import require_organization
from orgos_api.tool_runtime import approve_tool_call, create_tool_call
from orgos_api.tool_schemas import (
    AgentToolGrantCreate,
    AgentToolGrantRead,
    ToolAuditEventRead,
    ToolCallApproval,
    ToolCallCreate,
    ToolCallRead,
    ToolDefinitionRead,
    ToolEnableUpdate,
)

router = APIRouter(prefix="/api/v1/organizations/{organization_id}", tags=["agent-tools"])


@router.get("/tool-registry", response_model=list[ToolDefinitionRead])
async def list_tool_registry(
    organization_id: UUID, session: AsyncSession = Depends(get_session)
) -> list[ToolDefinition]:
    await require_organization(session, organization_id)
    rows = await session.scalars(select(ToolDefinition).order_by(ToolDefinition.code))
    return list(rows.all())


@router.get("/agents/{agent_id}/tool-grants", response_model=list[AgentToolGrantRead])
async def list_agent_grants(
    organization_id: UUID, agent_id: UUID, session: AsyncSession = Depends(get_session)
) -> list[AgentToolGrant]:
    await require_organization(session, organization_id)
    agent = await session.scalar(select(AgentInstance).where(
        AgentInstance.id == agent_id, AgentInstance.organization_id == organization_id
    ))
    if agent is None:
        raise HTTPException(404, "Agent not found.")
    rows = await session.scalars(select(AgentToolGrant).where(
        AgentToolGrant.organization_id == organization_id,
        AgentToolGrant.agent_id == agent_id,
    ).order_by(AgentToolGrant.created_at.desc()))
    return list(rows.all())


@router.post(
    "/agents/{agent_id}/tool-grants",
    response_model=AgentToolGrantRead,
    status_code=201,
)
async def grant_agent_tool(
    organization_id: UUID,
    agent_id: UUID,
    data: AgentToolGrantCreate,
    session: AsyncSession = Depends(get_session),
    actor: dict = Depends(get_approval_actor),
) -> AgentToolGrant:
    await require_organization(session, organization_id)
    agent = await session.scalar(select(AgentInstance).where(
        AgentInstance.id == agent_id, AgentInstance.organization_id == organization_id
    ))
    if agent is None:
        raise HTTPException(404, "Agent not found.")
    require_scoped_permission(actor, str(organization_id), "tool.grant", str(agent_id))
    tool = await session.get(ToolDefinition, data.tool_code)
    if tool is None:
        raise HTTPException(404, "Tool is not registered.")
    if data.enabled and not tool.enabled:
        raise HTTPException(409, "Tool is disabled in the registry.")
    existing = await session.scalar(select(AgentToolGrant).where(
        AgentToolGrant.organization_id == organization_id,
        AgentToolGrant.agent_id == agent_id,
        AgentToolGrant.tool_code == data.tool_code,
    ).with_for_update())
    if existing:
        existing.enabled = data.enabled
        existing.revision += 1
        existing.reason = data.reason
        existing.granted_by = actor["sub"]
        item = existing
    else:
        item = AgentToolGrant(
            organization_id=organization_id,
            agent_id=agent_id,
            tool_code=data.tool_code,
            enabled=data.enabled,
            granted_by=actor["sub"],
            reason=data.reason,
        )
        session.add(item)
    session.add(AuditEvent(
        organization_id=organization_id,
        actor_type="human",
        actor_id=actor["sub"],
        action="agent_tool_grant.enabled" if data.enabled else "agent_tool_grant.disabled",
        aggregate_type="agent_instance",
        aggregate_id=agent_id,
        payload={"tool_code": data.tool_code, "reason": data.reason},
    ))
    await session.commit()
    await session.refresh(item)
    return item


@router.post(
    "/execution-runs/{run_id}/tool-calls",
    response_model=ToolCallRead,
    status_code=201,
)
async def post_tool_call(
    organization_id: UUID,
    run_id: UUID,
    data: ToolCallCreate,
    session: AsyncSession = Depends(get_session),
) -> AgentToolCall:
    await require_organization(session, organization_id)
    return await create_tool_call(
        session, organization_id, run_id, data.tool_code, data.input, data.idempotency_key
    )


@router.get(
    "/execution-runs/{run_id}/tool-calls",
    response_model=list[ToolCallRead],
)
async def list_tool_calls(
    organization_id: UUID, run_id: UUID, session: AsyncSession = Depends(get_session)
) -> list[AgentToolCall]:
    await require_organization(session, organization_id)
    run = await session.scalar(select(AgentRun.id).where(
        AgentRun.id == run_id, AgentRun.organization_id == organization_id
    ))
    if run is None:
        raise HTTPException(404, "Execution run not found.")
    rows = await session.scalars(select(AgentToolCall).where(
        AgentToolCall.run_id == run_id,
        AgentToolCall.organization_id == organization_id,
    ).order_by(AgentToolCall.created_at))
    return list(rows.all())


@router.post(
    "/tool-calls/{call_id}/approval",
    response_model=ToolCallRead,
)
async def post_tool_call_approval(
    organization_id: UUID,
    call_id: UUID,
    data: ToolCallApproval,
    session: AsyncSession = Depends(get_session),
    actor: dict = Depends(get_approval_actor),
) -> AgentToolCall:
    await require_organization(session, organization_id)
    if str(organization_id) not in actor["org_ids"]:
        raise HTTPException(403, "Actor is not a member of this organization.")
    if "*" not in actor["agent_ids"]:
        call = await session.scalar(select(AgentToolCall).where(
            AgentToolCall.id == call_id,
            AgentToolCall.organization_id == organization_id,
        ))
        if call is None:
            raise HTTPException(404, "Tool call not found.")
        if str(call.agent_id) not in actor["agent_ids"]:
            raise HTTPException(403, "Actor is outside this Agent approval scope.")
    if "tool.approve" not in actor["permissions"]:
        raise HTTPException(403, "Actor lacks tool.approve permission.")
    target = await session.scalar(select(AgentToolCall).where(
        AgentToolCall.id == call_id,
        AgentToolCall.organization_id == organization_id,
    ))
    if target is None:
        raise HTTPException(404, "Tool call not found.")
    if target.risk_level in {"high", "critical"} and "tool.approve.high" not in actor["permissions"]:
        raise HTTPException(403, "High-risk tool approval requires tool.approve.high.")
    return await approve_tool_call(
        session, organization_id, call_id, data.approved, data.reason, actor["sub"]
    )


@router.put("/tool-registry/{tool_code}/enabled", response_model=ToolDefinitionRead)
async def set_tool_enabled(
    organization_id: UUID,
    tool_code: str,
    data: ToolEnableUpdate,
    session: AsyncSession = Depends(get_session),
    actor: dict = Depends(get_approval_actor),
) -> ToolDefinition:
    await require_organization(session, organization_id)
    require_scoped_permission(actor, str(organization_id), "tool.registry.manage")
    tool = await session.get(ToolDefinition, tool_code)
    if tool is None:
        raise HTTPException(404, "Tool is not registered.")
    if tool_code == "python_sandbox" and data.enabled and not settings.sandbox_python_enabled:
        raise HTTPException(
            409,
            "Set SANDBOX_PYTHON_ENABLED=true and restart API and tool-worker before enabling Python sandbox.",
        )
    tool.enabled = data.enabled
    session.add(AuditEvent(
        organization_id=organization_id,
        actor_type="human",
        actor_id=actor["sub"],
        action="tool_registry.enabled" if data.enabled else "tool_registry.disabled",
        aggregate_type="tool_definition",
        aggregate_id=uuid5(NAMESPACE_DNS, f"orgos-tool:{tool_code}"),
        payload={"tool_code": tool_code, "reason": data.reason},
    ))
    await session.commit()
    await session.refresh(tool)
    return tool


@router.get(
    "/execution-runs/{run_id}/tool-calls/{call_id}/audit-events",
    response_model=list[ToolAuditEventRead],
)
async def list_tool_call_audit_events(
    organization_id: UUID,
    run_id: UUID,
    call_id: UUID,
    session: AsyncSession = Depends(get_session),
) -> list[AuditEvent]:
    await require_organization(session, organization_id)
    call = await session.scalar(select(AgentToolCall.id).where(
        AgentToolCall.id == call_id,
        AgentToolCall.run_id == run_id,
        AgentToolCall.organization_id == organization_id,
    ))
    if call is None:
        raise HTTPException(404, "Tool call not found.")
    rows = await session.scalars(select(AuditEvent).where(
        AuditEvent.organization_id == organization_id,
        AuditEvent.aggregate_type == "agent_run",
        AuditEvent.aggregate_id == run_id,
        AuditEvent.payload["tool_call_id"].as_string() == str(call_id),
    ).order_by(AuditEvent.occurred_at, AuditEvent.id))
    return list(rows.all())
