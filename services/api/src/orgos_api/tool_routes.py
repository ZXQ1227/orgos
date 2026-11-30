from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from orgos_api.dependencies import get_session
from orgos_api.models import AgentInstance, AgentToolCall, AgentToolGrant, ToolDefinition
from orgos_api.services import require_organization
from orgos_api.config import settings
from orgos_api.models import AuditEvent
from orgos_api.tool_runtime import approve_tool_call, create_tool_call
from orgos_api.tool_schemas import (
    AgentToolGrantCreate,
    AgentToolGrantRead,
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
) -> AgentToolGrant:
    await require_organization(session, organization_id)
    agent = await session.scalar(select(AgentInstance).where(
        AgentInstance.id == agent_id, AgentInstance.organization_id == organization_id
    ))
    if agent is None:
        raise HTTPException(404, "Agent not found.")
    tool = await session.get(ToolDefinition, data.tool_code)
    if tool is None or not tool.enabled:
        raise HTTPException(404, "Tool is not registered or enabled.")
    existing = await session.scalar(select(AgentToolGrant).where(
        AgentToolGrant.organization_id == organization_id,
        AgentToolGrant.agent_id == agent_id,
        AgentToolGrant.tool_code == data.tool_code,
    ).with_for_update())
    if existing:
        existing.enabled = data.enabled
        existing.reason = data.reason
        existing.granted_by = "human:local-dev"
        item = existing
    else:
        item = AgentToolGrant(
            organization_id=organization_id,
            agent_id=agent_id,
            tool_code=data.tool_code,
            enabled=data.enabled,
            granted_by="human:local-dev",
            reason=data.reason,
        )
        session.add(item)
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
    exists = await session.scalar(select(AgentToolCall.id).where(
        AgentToolCall.run_id == run_id,
        AgentToolCall.organization_id == organization_id,
    ))
    run_exists = await session.scalar(
        select(AgentToolCall.run_id).where(
            AgentToolCall.run_id == run_id,
            AgentToolCall.organization_id == organization_id,
        )
    )
    if exists is None and run_exists is None:
        from orgos_api.models import AgentRun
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
) -> AgentToolCall:
    await require_organization(session, organization_id)
    return await approve_tool_call(
        session, organization_id, call_id, data.approved, data.reason
    )


@router.put("/tool-registry/{tool_code}/enabled", response_model=ToolDefinitionRead)
async def set_tool_enabled(
    organization_id: UUID,
    tool_code: str,
    data: ToolEnableUpdate,
    session: AsyncSession = Depends(get_session),
) -> ToolDefinition:
    await require_organization(session, organization_id)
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
        actor_id="human:local-dev",
        action="tool_registry.enabled" if data.enabled else "tool_registry.disabled",
        aggregate_type="tool_definition",
        aggregate_id=__import__("uuid").uuid5(__import__("uuid").NAMESPACE_DNS, tool_code),
        payload={"tool_code": tool_code, "reason": data.reason},
    ))
    await session.commit()
    await session.refresh(tool)
    return tool
