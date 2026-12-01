import hashlib
import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from orgos_api.models import (
    AgentToolCall,
    AuditEvent,
    ToolRecoveryCase,
    ToolRecoveryEvent,
)


def _timestamp_iso(value: datetime) -> str:
    normalized = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
    return normalized.isoformat()


def _event_hash(
    event_id,
    organization_id,
    case_id,
    event_type: str,
    actor_id: str,
    payload: dict,
    occurred_at: datetime,
    previous_event_hash: str | None,
) -> str:
    canonical = {
        "id": str(event_id),
        "organization_id": str(organization_id),
        "case_id": str(case_id),
        "event_type": event_type,
        "actor_id": actor_id,
        "payload": payload,
        "occurred_at": _timestamp_iso(occurred_at),
        "previous_event_hash": previous_event_hash,
    }
    encoded = json.dumps(
        canonical, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode()
    return hashlib.sha256(encoded).hexdigest()


async def append_tool_recovery_event(
    session: AsyncSession,
    case: ToolRecoveryCase,
    event_type: str,
    actor_id: str,
    payload: dict,
    occurred_at: datetime | None = None,
) -> ToolRecoveryEvent:
    await session.scalar(
        select(ToolRecoveryCase).where(
            ToolRecoveryCase.id == case.id,
            ToolRecoveryCase.organization_id == case.organization_id,
        ).with_for_update()
    )
    previous = await session.scalar(
        select(ToolRecoveryEvent)
        .where(
            ToolRecoveryEvent.organization_id == case.organization_id,
            ToolRecoveryEvent.case_id == case.id,
        )
        .order_by(ToolRecoveryEvent.occurred_at.desc(), ToolRecoveryEvent.id.desc())
        .limit(1)
        .with_for_update()
    )
    event_id = uuid4()
    timestamp = occurred_at or datetime.now(UTC)
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=UTC)
    if previous is not None:
        previous_timestamp = previous.occurred_at
        if previous_timestamp.tzinfo is None:
            previous_timestamp = previous_timestamp.replace(tzinfo=UTC)
        if timestamp <= previous_timestamp:
            timestamp = previous_timestamp + timedelta(microseconds=1)
    previous_hash = previous.event_hash if previous else None
    digest = _event_hash(
        event_id, case.organization_id, case.id, event_type,
        actor_id, payload, timestamp, previous_hash,
    )
    event = ToolRecoveryEvent(
        id=event_id,
        organization_id=case.organization_id,
        case_id=case.id,
        event_type=event_type,
        actor_id=actor_id,
        payload=payload,
        previous_event_hash=previous_hash,
        event_hash=digest,
        occurred_at=timestamp,
    )
    session.add(event)
    return event


def verify_tool_recovery_event_chain(events: list[ToolRecoveryEvent]) -> bool:
    previous_hash = None
    for event in events:
        expected = _event_hash(
            event.id,
            event.organization_id,
            event.case_id,
            event.event_type,
            event.actor_id,
            event.payload,
            event.occurred_at,
            previous_hash,
        )
        if event.previous_event_hash != previous_hash or event.event_hash != expected:
            return False
        previous_hash = event.event_hash
    return True


async def ensure_tool_recovery_case(
    session: AsyncSession,
    call: AgentToolCall,
    reason: str,
) -> ToolRecoveryCase:
    await session.scalar(
        select(AgentToolCall).where(
            AgentToolCall.id == call.id,
            AgentToolCall.organization_id == call.organization_id,
        ).with_for_update()
    )
    case = await session.scalar(
        select(ToolRecoveryCase)
        .where(
            ToolRecoveryCase.organization_id == call.organization_id,
            ToolRecoveryCase.tool_call_id == call.id,
        )
        .with_for_update()
    )
    if case is not None:
        if case.status == "resolved":
            now = datetime.now(UTC)
            case.status = "open"
            case.episode += 1
            case.version += 1
            case.opened_reason = reason
            case.opened_at = now
            case.resolved_outcome = None
            case.resolution_action = None
            case.resolution_reason = None
            case.resolved_by = None
            case.resolved_at = None
            payload = {
                "tool_call_id": str(call.id),
                "tool_code": call.tool_code,
                "tool_version": call.tool_version,
                "idempotency_key": call.idempotency_key,
                "side_effect_mode": call.side_effect_mode,
                "input_hash": call.input_hash,
                "error_code": call.error_code,
                "lease_generation": call.lease_generation,
                "reason": reason,
                "episode": case.episode,
            }
            await append_tool_recovery_event(
                session, case, "case_reopened", "system:tool-runtime", payload, now
            )
            session.add(AuditEvent(
                organization_id=call.organization_id,
                actor_type="system",
                actor_id="system:tool-runtime",
                action="tool_recovery.reopened",
                aggregate_type="agent_run",
                aggregate_id=call.run_id,
                payload={"recovery_case_id": str(case.id), **payload},
            ))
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
        "idempotency_key": call.idempotency_key,
        "side_effect_mode": call.side_effect_mode,
        "input_hash": call.input_hash,
        "error_code": call.error_code,
        "lease_generation": call.lease_generation,
        "reason": reason,
        "episode": case.episode,
    }
    await append_tool_recovery_event(
        session, case, "case_opened", "system:tool-runtime", payload
    )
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
