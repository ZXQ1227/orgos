import hashlib
import json
import re
from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from jsonschema import Draft202012Validator, SchemaError, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from orgos_api.approval_auth import get_approval_actor, require_scoped_permission
from orgos_api.dependencies import get_session
from orgos_api.models import (
    AgentRun,
    AgentRunEvent,
    AgentToolCall,
    AgentToolGrant,
    AuditEvent,
    ToolDefinition,
    ToolRecoveryCase,
    ToolRecoveryEvent,
)
from orgos_api.recovery_evidence import verify_signed_evidence
from orgos_api.services import require_organization
from orgos_api.tool_recovery import append_tool_recovery_event, verify_tool_recovery_event_chain
from orgos_api.tool_schemas import (
    ToolRecoveryCaseRead,
    ToolRecoveryEvidenceCreate,
    ToolRecoveryResolve,
)
from orgos_api.worker_identity import WorkerDelegationError, assert_worker_identity_active

router = APIRouter(
    prefix="/api/v1/organizations/{organization_id}/tool-recovery",
    tags=["tool-recovery"],
)

_ALLOWED_EVIDENCE_TYPES = {
    "provider_lookup",
    "downstream_lookup",
    "webhook_delivery",
    "transaction_receipt",
    "operator_note",
    "external_reference",
}
_FORBIDDEN_KEY_PARTS = {
    "authorization", "password", "passwd", "secret", "token", "api_key",
    "access_key", "private_key", "credential",
}
_EXTERNAL_EVIDENCE_TYPES = {
    "provider_lookup",
    "downstream_lookup",
    "webhook_delivery",
    "transaction_receipt",
    "external_reference",
}
_SECRET_VALUE_PATTERN = re.compile(
    r"(?:authorization|bearer|api[_-]?key|access[_-]?token|password|secret)"
    r"\s*[:=]\s*[^&\s]+",
    re.IGNORECASE,
)


def _reject_secret_fields(value: object) -> None:
    if isinstance(value, str) and _SECRET_VALUE_PATTERN.search(value):
        raise HTTPException(422, "Evidence must not contain credential values.")
    if isinstance(value, dict):
        for key, child in value.items():
            normalized = str(key).lower().replace("-", "_")
            if any(part in normalized for part in _FORBIDDEN_KEY_PARTS):
                raise HTTPException(422, "Evidence must not contain credentials or secrets.")
            _reject_secret_fields(child)
    elif isinstance(value, list):
        for child in value:
            _reject_secret_fields(child)


async def _case_read(session: AsyncSession, case: ToolRecoveryCase) -> dict:
    events = await session.scalars(
        select(ToolRecoveryEvent)
        .where(
            ToolRecoveryEvent.organization_id == case.organization_id,
            ToolRecoveryEvent.case_id == case.id,
        )
        .order_by(ToolRecoveryEvent.occurred_at, ToolRecoveryEvent.id)
    )
    event_rows = list(events.all())
    return {
        "id": case.id,
        "organization_id": case.organization_id,
        "tool_call_id": case.tool_call_id,
        "status": case.status,
        "episode": case.episode,
        "opened_reason": case.opened_reason,
        "opened_at": case.opened_at,
        "resolved_outcome": case.resolved_outcome,
        "resolution_action": case.resolution_action,
        "resolution_reason": case.resolution_reason,
        "resolved_by": case.resolved_by,
        "resolved_at": case.resolved_at,
        "version": case.version,
        "chain_valid": verify_tool_recovery_event_chain(event_rows),
        "events": event_rows,
    }


async def _authorized_case(
    session: AsyncSession,
    organization_id: UUID,
    case_id: UUID,
    actor: dict,
    permission: str,
) -> tuple[ToolRecoveryCase, AgentToolCall]:
    case = await session.scalar(
        select(ToolRecoveryCase).where(
            ToolRecoveryCase.id == case_id,
            ToolRecoveryCase.organization_id == organization_id,
        )
    )
    if case is None:
        raise HTTPException(404, "Recovery case not found.")
    call = await session.scalar(
        select(AgentToolCall).where(
            AgentToolCall.id == case.tool_call_id,
            AgentToolCall.organization_id == organization_id,
        )
    )
    if call is None:
        raise HTTPException(404, "Tool call not found.")
    require_scoped_permission(
        actor, str(organization_id), permission, str(call.agent_id)
    )
    return case, call


@router.get("/cases", response_model=list[ToolRecoveryCaseRead])
async def list_recovery_cases(
    organization_id: UUID,
    status: str = "open",
    session: AsyncSession = Depends(get_session),
    actor: dict = Depends(get_approval_actor),
) -> list[dict]:
    await require_organization(session, organization_id)
    require_scoped_permission(actor, str(organization_id), "tool.recovery.read")
    query = (
        select(ToolRecoveryCase)
        .join(AgentToolCall, AgentToolCall.id == ToolRecoveryCase.tool_call_id)
        .where(
            ToolRecoveryCase.organization_id == organization_id,
            AgentToolCall.organization_id == organization_id,
        )
    )
    if "*" not in actor["agent_ids"]:
        query = query.where(AgentToolCall.agent_id.in_(actor["agent_ids"]))
    if status != "all":
        query = query.where(ToolRecoveryCase.status == status)
    rows = await session.scalars(query.order_by(ToolRecoveryCase.opened_at.desc()).limit(200))
    return [await _case_read(session, case) for case in rows.all()]


@router.get("/cases/{case_id}", response_model=ToolRecoveryCaseRead)
async def get_recovery_case(
    organization_id: UUID,
    case_id: UUID,
    session: AsyncSession = Depends(get_session),
    actor: dict = Depends(get_approval_actor),
) -> dict:
    await require_organization(session, organization_id)
    case, _ = await _authorized_case(session, organization_id, case_id, actor, "tool.recovery.read")
    return await _case_read(session, case)


@router.post("/cases/{case_id}/evidence", response_model=ToolRecoveryCaseRead)
async def add_recovery_evidence(
    organization_id: UUID,
    case_id: UUID,
    data: ToolRecoveryEvidenceCreate,
    session: AsyncSession = Depends(get_session),
    actor: dict = Depends(get_approval_actor),
) -> dict:
    await require_organization(session, organization_id)
    case, call = await _authorized_case(session, organization_id, case_id, actor, "tool.recovery.evidence")
    call = await session.scalar(
        select(AgentToolCall).where(
            AgentToolCall.id == call.id,
            AgentToolCall.organization_id == organization_id,
        ).with_for_update()
    )
    case = await session.scalar(
        select(ToolRecoveryCase).where(
            ToolRecoveryCase.id == case_id,
            ToolRecoveryCase.organization_id == organization_id,
        ).with_for_update()
    )
    if case is None or case.status != "open" or call.status != "unknown_outcome":
        raise HTTPException(409, "Evidence can only be appended to an open unknown-outcome case.")
    if data.evidence_type not in _ALLOWED_EVIDENCE_TYPES:
        raise HTTPException(422, "Unsupported evidence type.")
    details = data.details
    _reject_secret_fields(data.source)
    _reject_secret_fields(data.reference or "")
    _reject_secret_fields(data.summary)
    _reject_secret_fields(details)
    try:
        encoded = json.dumps(
            details, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
        ).encode()
    except (TypeError, ValueError) as exc:
        raise HTTPException(422, "Evidence details must be finite JSON data.") from exc
    if len(encoded) > 16_000:
        raise HTTPException(413, "Evidence details exceed the 16 KB limit.")
    details_hash = hashlib.sha256(encoded).hexdigest()
    verification = verify_signed_evidence(
        organization_id=organization_id,
        case_id=case.id,
        episode=case.episode,
        tool_call_id=call.id,
        tool_code=call.tool_code,
        tool_version=call.tool_version,
        idempotency_key=call.idempotency_key,
        input_hash=call.input_hash,
        receipt_id=data.receipt_id,
        outcome=data.outcome,
        evidence_type=data.evidence_type,
        source=data.source,
        reference=data.reference,
        observed_at=data.observed_at,
        summary=data.summary,
        details=details,
        signature=data.signature,
    )
    if verification["verified"] and data.receipt_id:
        duplicate = next((
            event for event in (await session.scalars(
                select(ToolRecoveryEvent).where(ToolRecoveryEvent.case_id == case.id)
            )).all()
            if event.event_type == "evidence_added"
            and event.payload.get("episode") == case.episode
            and event.payload.get("receipt_id") == data.receipt_id
        ), None)
        if duplicate is not None:
            if (
                duplicate.payload.get("details_hash") == details_hash
                and duplicate.payload.get("signature") == data.signature
                and duplicate.payload.get("outcome") == data.outcome
            ):
                return await _case_read(session, case)
            raise HTTPException(409, "Receipt ID was already used with different evidence.")
    case.version += 1
    await append_tool_recovery_event(
        session,
        case,
        "evidence_added",
        actor["sub"],
        {
            "evidence_type": data.evidence_type,
            "source": data.source,
            "reference": data.reference,
            "receipt_id": data.receipt_id,
            "outcome": data.outcome,
            "observed_at": data.observed_at.isoformat() if data.observed_at else None,
            "summary": data.summary,
            "details": details,
            "details_hash": details_hash,
            "episode": case.episode,
            "signature": data.signature,
            "verification": verification,
        },
    )
    session.add(AuditEvent(
        organization_id=organization_id,
        actor_type=actor.get("actor_type", "human"),
        actor_id=actor["sub"],
        action="tool_recovery.evidence_added",
        aggregate_type="agent_run",
        aggregate_id=call.run_id,
        payload={
            "recovery_case_id": str(case.id),
            "tool_call_id": str(call.id),
            "evidence_type": data.evidence_type,
            "details_hash": hashlib.sha256(encoded).hexdigest(),
        },
    ))
    await session.commit()
    await session.refresh(case)
    return await _case_read(session, case)


@router.post("/cases/{case_id}/resolve", response_model=ToolRecoveryCaseRead)
async def resolve_recovery_case(
    organization_id: UUID,
    case_id: UUID,
    data: ToolRecoveryResolve,
    session: AsyncSession = Depends(get_session),
    actor: dict = Depends(get_approval_actor),
) -> dict:
    await require_organization(session, organization_id)
    case, call = await _authorized_case(session, organization_id, case_id, actor, "tool.recovery.resolve")
    call = await session.scalar(
        select(AgentToolCall).where(
            AgentToolCall.id == call.id,
            AgentToolCall.organization_id == organization_id,
        ).with_for_update()
    )
    case = await session.scalar(
        select(ToolRecoveryCase).where(
            ToolRecoveryCase.id == case_id,
            ToolRecoveryCase.organization_id == organization_id,
        ).with_for_update()
    )
    if case is None or case.status != "open":
        raise HTTPException(409, "Recovery case is not open.")
    if case.version != data.expected_version:
        raise HTTPException(409, "Recovery case changed. Refresh before deciding.")
    if call.status != "unknown_outcome":
        raise HTTPException(409, "Only unknown-outcome tool calls can be reconciled.")
    delivered_result = await session.scalar(
        select(AgentRunEvent.id).where(
            AgentRunEvent.run_id == call.run_id,
            AgentRunEvent.event_type == "provider.tool_result",
            AgentRunEvent.payload["tool_call_id"].as_string() == str(call.id),
        ).limit(1)
    )
    if delivered_result is not None and data.outcome != "inconclusive":
        raise HTTPException(
            409,
            "This legacy unknown outcome was already delivered to the Agent. "
            "Do not rewrite its provider history; reconcile in a new run.",
        )
    evidence_rows = await session.scalars(
        select(ToolRecoveryEvent).where(
            ToolRecoveryEvent.case_id == case.id,
        )
    )
    evidence_records = list(evidence_rows.all())
    evidence_contributors = {
        event.actor_id
        for event in evidence_records
        if event.event_type == "evidence_added"
        and event.payload.get("episode") == case.episode
        and event.actor_id
    }
    if actor.get("sub") in evidence_contributors:
        raise HTTPException(
            403,
            "Recovery decision must be made by an actor independent from evidence contributors.",
        )
    has_external_evidence = any(
        event.event_type == "evidence_added"
        and event.payload.get("evidence_type") in _EXTERNAL_EVIDENCE_TYPES
        and event.payload.get("episode") == case.episode
        and event.payload.get("verification", {}).get("verified") is True
        and event.payload.get("outcome") in {"succeeded", "not_executed", "unknown"}
        for event in evidence_records
    )
    if not has_external_evidence:
        raise HTTPException(
            409, "Add at least one external-system evidence record before resolution."
        )
    episode_opening = next((
        event for event in evidence_records
        if event.event_type in {"case_opened", "case_reopened"}
        and event.payload.get("episode") == case.episode
    ), None)
    if (
        episode_opening is None
        or episode_opening.payload.get("idempotency_key") != call.idempotency_key
        or episode_opening.payload.get("input_hash") != call.input_hash
        or episode_opening.payload.get("tool_version") != call.tool_version
    ):
        raise HTTPException(
            409, "ToolCall replay identity changed after this recovery episode was opened."
        )
    now = datetime.now(UTC)
    parent = await session.scalar(
        select(AgentRun).where(
            AgentRun.id == call.run_id,
            AgentRun.organization_id == organization_id,
        ).with_for_update()
    )
    if parent is None:
        raise HTTPException(409, "Parent Agent run no longer exists.")
    if data.outcome == "confirmed_succeeded":
        require_scoped_permission(
            actor, str(organization_id), "tool.recovery.confirm", str(call.agent_id)
        )
        if not any(
            event.event_type == "evidence_added"
            and event.payload.get("episode") == case.episode
            and event.payload.get("verification", {}).get("verified") is True
            and event.payload.get("outcome") == "succeeded"
            for event in evidence_records
        ):
            raise HTTPException(409, "A signed succeeded receipt is required to confirm success.")
        if data.verified_result is None:
            raise HTTPException(422, "A verified result payload is required for confirmed success.")
        if not isinstance(call.output_schema_snapshot, dict) or not call.output_schema_snapshot:
            raise HTTPException(
                409,
                "This ToolCall has no immutable output-schema snapshot; success cannot be accepted.",
            )
        try:
            Draft202012Validator.check_schema(call.output_schema_snapshot)
            Draft202012Validator(call.output_schema_snapshot).validate(data.verified_result)
        except (SchemaError, ValidationError) as exc:
            raise HTTPException(422, "Verified result does not satisfy the ToolCall output schema.") from exc
        try:
            encoded = json.dumps(
                data.verified_result,
                sort_keys=True,
                ensure_ascii=False,
                separators=(",", ":"),
                allow_nan=False,
            ).encode()
        except (TypeError, ValueError) as exc:
            raise HTTPException(422, "Verified result must be finite JSON data.") from exc
        if len(encoded) > 64_000:
            raise HTTPException(413, "Verified result exceeds the 64 KB tool output limit.")
        verified_result_hash = hashlib.sha256(encoded).hexdigest()
        evidence_binds_result = any(
            event.payload.get("episode") == case.episode
            and event.payload.get("verification", {}).get("verified") is True
            and (
                event.payload.get("details", {}).get("result") == data.verified_result
                or event.payload.get("details", {}).get("result_hash") == verified_result_hash
            )
            for event in evidence_records
        )
        if not evidence_binds_result:
            raise HTTPException(
                409,
                "Signed downstream evidence must bind the exact verified result or its hash.",
            )
        call.result_json = data.verified_result
        call.output_hash = hashlib.sha256(encoded).hexdigest()
        call.status = "completed"
        call.lease_owner = None
        call.lease_expires_at = None
        call.completed_at = now
        call.error_code = None
        call.error_message = None
        case.status = "resolved"
        case.resolution_action = "accept_verified_success"
        case.resolved_at = now
        if parent.cancel_requested_at is None:
            parent.status = "awaiting_tool_result"
    elif data.outcome == "confirmed_not_executed":
        require_scoped_permission(
            actor, str(organization_id), "tool.recovery.replay", str(call.agent_id)
        )
        if not any(
            event.event_type == "evidence_added"
            and event.payload.get("episode") == case.episode
            and event.payload.get("verification", {}).get("verified") is True
            and event.payload.get("outcome") == "not_executed"
            for event in evidence_records
        ):
            raise HTTPException(409, "A signed not_executed receipt is required before replay.")
        try:
            await assert_worker_identity_active(parent, session)
        except WorkerDelegationError as exc:
            raise HTTPException(
                409, "The initiating identity has been revoked or is no longer active."
            ) from exc
        if parent.cancel_requested_at is not None or parent.delegation_revoked_at is not None:
            raise HTTPException(
                409,
                "Parent Agent run is cancelled or its delegation was revoked; "
                "the tool call cannot be requeued.",
            )
        tool = await session.get(ToolDefinition, call.tool_code)
        grant = await session.scalar(select(AgentToolGrant).where(
            AgentToolGrant.organization_id == organization_id,
            AgentToolGrant.agent_id == call.agent_id,
            AgentToolGrant.tool_code == call.tool_code,
            AgentToolGrant.enabled.is_(True),
        ))
        if tool is None or not tool.enabled or grant is None:
            raise HTTPException(409, "Tool or Agent grant is no longer enabled; create a new reviewed call.")
        if (
            tool.version != call.tool_version
            or tool.side_effect_mode != call.side_effect_mode
            or tool.requires_approval != call.requires_approval
            or tool.risk_level != call.risk_level
            or tool.output_schema != call.output_schema_snapshot
            or tool.replay_policy != call.replay_policy_snapshot
        ):
            raise HTTPException(409, "Tool definition changed; create a new reviewed call.")
        call.status = "awaiting_approval" if call.requires_approval else "queued"
        call.started_at = None
        call.completed_at = None
        call.lease_owner = None
        call.lease_expires_at = None
        call.error_code = None
        call.error_message = None
        call.result_json = None
        call.output_hash = None
        call.approved_by = None
        call.approved_at = None
        call.approval_expires_at = None
        call.approval_scope_hash = None
        call.approval_reason = None
        case.status = "resolved"
        case.resolution_action = "requeue_confirmed_not_executed"
        case.resolved_at = now
        if parent.cancel_requested_at is None:
            parent.status = "awaiting_tool_approval" if call.requires_approval else "awaiting_tool_result"
    else:
        if data.verified_result is not None:
            raise HTTPException(422, "Do not attach a result payload to an inconclusive decision.")
        case.status = "open"
        case.resolution_action = "hold_for_more_evidence"

    case.resolved_outcome = data.outcome
    case.resolution_reason = data.reason
    case.resolved_by = actor["sub"]
    case.version += 1
    await append_tool_recovery_event(
        session,
        case,
        "decision_recorded",
        actor["sub"],
        {
            "outcome": data.outcome,
            "action": case.resolution_action,
            "reason": data.reason,
            "tool_call_id": str(call.id),
            "input_hash": call.input_hash,
            "output_hash": call.output_hash,
            "idempotency_key": call.idempotency_key,
            "replay_policy": call.replay_policy_snapshot,
            "tool_version": call.tool_version,
            "episode": case.episode,
            "version": case.version,
        },
        occurred_at=now,
    )
    session.add(AuditEvent(
        organization_id=organization_id,
        actor_type=actor.get("actor_type", "human"),
        actor_id=actor["sub"],
        action="tool_recovery.decision_recorded",
        aggregate_type="agent_run",
        aggregate_id=call.run_id,
        payload={
            "recovery_case_id": str(case.id),
            "tool_call_id": str(call.id),
            "outcome": data.outcome,
            "action": case.resolution_action,
            "input_hash": call.input_hash,
            "output_hash": call.output_hash,
            "idempotency_key": call.idempotency_key,
            "replay_policy": call.replay_policy_snapshot,
            "tool_version": call.tool_version,
            "episode": case.episode,
            "case_version": case.version,
        },
    ))
    await session.commit()
    await session.refresh(case)
    return await _case_read(session, case)
