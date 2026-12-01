from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from orgos_api.models import (
    AgentToolCall,
    AuditEvent,
    ToolRecoveryCase,
    ToolRecoveryEvent,
)


async def ensure_tool_recovery_case(
    session: AsyncSession,
    call: AgentToolCall,
    reason: str,
) -> ToolRecoveryCase:
    case = await session.scalar(
        select(ToolRecoveryCase)
        .where(
            ToolRecoveryCase.organization_id == call.organization_id,
            ToolRecoveryCase.tool_call_id == call.id,
        )
        .with_for_update()
    )
    if case is not None:
        return case
    case = ToolRecoveryCase(
        organization_id=call.organization_id,
        tool_call_id=call.id,
        status="open",
        opened_reason=reason,
        version=1,
    )
    session.add(case)
    await session.flush()
    payload = {
        "tool_call_id": str(call.id),
        "tool_code": call.tool_code,
        "tool_version": call.tool_version,
        "side_effect_mode": call.side_effect_mode,
        "input_hash": call.input_hash,
        "error_code": call.error_code,
        "lease_generation": call.lease_generation,
        "reason": reason,
    }
    session.add(ToolRecoveryEvent(
        organization_id=call.organization_id,
        case_id=case.id,
        event_type="case_opened",
        actor_id="system:tool-runtime",
        payload=payload,
    ))
    session.add(AuditEvent(
        organization_id=call.organization_id,
        actor_type="system",
        actor_id="system:tool-runtime",
        action="tool_recovery.opened",
        aggregate_type="agent_run",
        aggregate_id=call.run_id,
        payload={"recovery_case_id": str(case.id), **payload},
    ))
    return case
