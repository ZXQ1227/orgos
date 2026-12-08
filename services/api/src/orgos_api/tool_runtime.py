import ast
import asyncio
import hashlib
import json
import math
import os
from datetime import UTC, datetime, timedelta
from uuid import UUID

import httpx
from fastapi import HTTPException
from jsonschema import Draft202012Validator, SchemaError, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from orgos_api.api_authorization import current_actor_context, current_actor_identity
from orgos_api.approval_auth import require_scoped_permission
from orgos_api.config import settings
from orgos_api.identity_revocation import identifier_digest, lock_identity_subject
from orgos_api.models import (
    AgentRun,
    AgentRunEvent,
    AgentToolCall,
    AgentToolGrant,
    AuditEvent,
    SandboxInvocation,
    ToolDefinition,
)
from orgos_api.sandbox_identity import (
    create_sandbox_envelope,
    verify_sandbox_response,
)
from orgos_api.tool_recovery import ensure_tool_recovery_case
from orgos_api.worker_identity import (
    WorkerDelegationError,
    WorkerDelegationRevoked,
    assert_worker_identity_active,
    bind_worker_identity,
    ensure_worker_delegation_active,
)

MAX_TOOL_INPUT_BYTES = 32_000
MAX_TOOL_OUTPUT_BYTES = 64_000


def _crash_at_test_point(point: str) -> None:
    """Hard-crash a Worker only at explicit CI test failpoints."""
    if settings.app_env == "test" and os.getenv("ORGOS_TEST_CRASH_POINT") == point:
        os._exit(91)


def _approval_scope_hash(call: AgentToolCall, grant: AgentToolGrant) -> str:
    return _json_hash({
        "organization_id": str(call.organization_id),
        "run_id": str(call.run_id),
        "agent_id": str(call.agent_id),
        "tool_code": call.tool_code,
        "tool_version": call.tool_version,
        "input_hash": call.input_hash,
        "risk_level": call.risk_level,
        "requires_approval": call.requires_approval,
        "side_effect_mode": call.side_effect_mode,
        "grant_id": str(grant.id),
        "grant_revision": grant.revision,
        "grant_enabled": grant.enabled,
    })


def _json_hash(value: dict) -> str:
    raw = json.dumps(
        value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    )
    return hashlib.sha256(raw.encode()).hexdigest()


def _calculate(expression: str) -> float | int:
    if len(expression) > 500:
        raise ValueError("Expression is too long.")
    tree = ast.parse(expression, mode="eval")

    def visit(node: ast.AST) -> float | int:
        if isinstance(node, ast.Expression):
            return visit(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            if not math.isfinite(float(node.value)) or abs(node.value) > 1e100:
                raise ValueError("Numeric literal is outside the allowed range.")
            return node.value
        if isinstance(node, ast.BinOp) and type(node.op) in {
            ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow
        }:
            left, right = visit(node.left), visit(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > 12:
                raise ValueError("Exponent is outside the allowed range.")
            result = {
                ast.Add: lambda: left + right,
                ast.Sub: lambda: left - right,
                ast.Mult: lambda: left * right,
                ast.Div: lambda: left / right,
                ast.FloorDiv: lambda: left // right,
                ast.Mod: lambda: left % right,
                ast.Pow: lambda: left**right,
            }[type(node.op)]()
            if not math.isfinite(float(result)) or abs(result) > 1e100:
                raise ValueError("Calculation result is outside the allowed range.")
            return result
        if isinstance(node, ast.UnaryOp) and type(node.op) in {ast.UAdd, ast.USub}:
            value = visit(node.operand)
            return value if isinstance(node.op, ast.UAdd) else -value
        raise ValueError("Only numeric arithmetic is allowed.")

    return visit(tree)


async def create_tool_call(
    session: AsyncSession,
    organization_id: UUID,
    run_id: UUID,
    tool_code: str,
    input_data: dict,
    idempotency_key: str,
    *,
    commit: bool = True,
) -> AgentToolCall:
    run = await session.scalar(
        select(AgentRun).where(
            AgentRun.id == run_id, AgentRun.organization_id == organization_id
        ).with_for_update()
    )
    if run is None:
        raise HTTPException(404, "Execution run not found.")
    actor = current_actor_context.get()
    if actor is None:
        raise HTTPException(401, "A verified principal is required to invoke a Tool.")
    try:
        actor = await assert_worker_identity_active(run, session)
    except WorkerDelegationError as exc:
        raise HTTPException(409, "The initiating identity is no longer active.") from exc
    ensure_worker_delegation_active(actor)
    require_scoped_permission(actor, str(organization_id), "tool.invoke", str(run.agent_id))
    if (
        run.status != "running"
        or run.cancel_requested_at is not None
        or run.delegation_revoked_at is not None
    ):
        raise HTTPException(409, "Tools can only be invoked by an active, authorized Agent run.")
    try:
        encoded = json.dumps(
            input_data, ensure_ascii=False, separators=(",", ":"), allow_nan=False
        ).encode()
        input_hash = _json_hash(input_data)
    except (TypeError, ValueError) as exc:
        raise HTTPException(422, "Tool input must be finite JSON data.") from exc
    if len(encoded) > MAX_TOOL_INPUT_BYTES:
        raise HTTPException(413, "Tool input exceeds the 32 KB limit.")
    existing = await session.scalar(
        select(AgentToolCall).where(
            AgentToolCall.organization_id == organization_id,
            AgentToolCall.idempotency_key == idempotency_key,
        )
    )
    if existing:
        if (
            existing.run_id != run_id
            or existing.tool_code != tool_code
            or existing.input_hash != input_hash
        ):
            raise HTTPException(409, "Idempotency key was reused with a different tool request.")
        return existing
    tool = await session.get(ToolDefinition, tool_code)
    if tool is None or not tool.enabled:
        raise HTTPException(404, "Tool is not registered or is disabled.")
    grant = await session.scalar(
        select(AgentToolGrant).where(
            AgentToolGrant.organization_id == organization_id,
            AgentToolGrant.agent_id == run.agent_id,
            AgentToolGrant.tool_code == tool_code,
            AgentToolGrant.enabled.is_(True),
        )
    )
    if grant is None:
        raise HTTPException(403, "Agent does not have an explicit grant for this tool.")
    if not isinstance(tool.output_schema, dict) or not tool.output_schema:
        raise HTTPException(409, "Tool output schema is not configured; execution is disabled.")
    if tool.replay_policy not in {"manual_only", "pure"}:
        raise HTTPException(409, "Tool replay policy requires a registered downstream adapter.")
    if tool.replay_policy == "pure" and tool.side_effect_mode != "pure":
        raise HTTPException(409, "Pure replay policy is only valid for pure tools.")
    try:
        Draft202012Validator.check_schema(tool.output_schema)
        Draft202012Validator(tool.input_schema).validate(input_data)
    except (SchemaError, ValidationError) as exc:
        raise HTTPException(422, "Tool input/output schema validation failed.") from exc
    status = "awaiting_approval" if tool.requires_approval else "queued"
    call = AgentToolCall(
        organization_id=organization_id,
        run_id=run.id,
        agent_id=run.agent_id,
        tool_code=tool_code,
        tool_version=tool.version,
        side_effect_mode=tool.side_effect_mode,
        idempotency_key=idempotency_key,
        input_json=input_data,
        input_hash=input_hash,
        output_schema_snapshot=tool.output_schema,
        replay_policy_snapshot=tool.replay_policy,
        status=status,
        risk_level=tool.risk_level,
        requires_approval=tool.requires_approval,
    )
    session.add(call)
    await session.flush()
    session.add(AgentRunEvent(
        organization_id=organization_id,
        run_id=run.id,
        event_type="tool.call_created",
        payload={
            "tool_call_id": str(call.id), "tool_code": tool_code,
            "tool_version": tool.version, "input_hash": call.input_hash,
            "risk_level": call.risk_level, "requires_approval": call.requires_approval,
            "status": status,
        },
    ))
    session.add(AuditEvent(
        organization_id=organization_id,
        actor_type="agent",
        actor_id=str(run.agent_id),
        action="tool_call.created",
        aggregate_type="agent_run",
        aggregate_id=run.id,
        payload={
            "tool_call_id": str(call.id), "tool_code": tool_code,
            "tool_version": tool.version, "input_hash": call.input_hash,
            "risk_level": call.risk_level, "requires_approval": call.requires_approval,
            "status": status,
        },
    ))
    if commit:
        await session.commit()
        await session.refresh(call)
    else:
        await session.flush()
    return call


async def approve_tool_call(
    session: AsyncSession,
    organization_id: UUID,
    call_id: UUID,
    approved: bool,
    reason: str,
    actor_id: str,
) -> AgentToolCall:
    call = await session.scalar(
        select(AgentToolCall).where(
            AgentToolCall.id == call_id,
            AgentToolCall.organization_id == organization_id,
        ).with_for_update()
    )
    if call is None:
        raise HTTPException(404, "Tool call not found.")
    if call.status != "awaiting_approval":
        raise HTTPException(409, "Tool call is not awaiting approval.")
    parent = await session.scalar(select(AgentRun).where(
        AgentRun.id == call.run_id,
        AgentRun.organization_id == organization_id,
    ).with_for_update())
    if (
        parent is None
        or parent.status not in {"running", "awaiting_tool_approval"}
        or parent.cancel_requested_at is not None
    ):
        raise HTTPException(409, "Parent Agent run is no longer active.")
    grant = await session.scalar(select(AgentToolGrant).where(
        AgentToolGrant.organization_id == organization_id,
        AgentToolGrant.agent_id == call.agent_id,
        AgentToolGrant.tool_code == call.tool_code,
        AgentToolGrant.enabled.is_(True),
    ))
    if grant is None:
        raise HTTPException(409, "Agent tool grant was revoked; approval is unavailable.")
    scope_hash = _approval_scope_hash(call, grant)
    linked = await session.scalar(select(AgentRunEvent.id).where(
        AgentRunEvent.run_id == call.run_id,
        AgentRunEvent.event_type == "tool.call_linked",
        AgentRunEvent.payload["tool_call_id"].as_string() == str(call.id),
    ))
    call.approved_by = actor_id
    call.approval_scope_hash = scope_hash
    call.approved_at = datetime.now(UTC)
    call.approval_expires_at = call.approved_at + timedelta(minutes=15)
    call.approval_reason = reason
    call.status = "queued" if approved else "rejected"
    call.error_code = None if approved else "approval_rejected"
    call.error_message = None if approved else reason[:2000]
    if linked is not None:
        parent.status = "awaiting_tool_result"
    session.add(AgentRunEvent(
        organization_id=organization_id,
        run_id=call.run_id,
        event_type="tool.call_approved" if approved else "tool.call_rejected",
        payload={
            "tool_call_id": str(call.id), "tool_code": call.tool_code,
            "tool_version": call.tool_version, "input_hash": call.input_hash,
            "approval_scope_hash": scope_hash,
            "approval_expires_at": call.approval_expires_at.isoformat(), "reason": reason,
        },
    ))
    session.add(AuditEvent(
        organization_id=organization_id,
        actor_type="human",
        actor_id=actor_id,
        action="tool_call.approved" if approved else "tool_call.rejected",
        aggregate_type="agent_run",
        aggregate_id=call.run_id,
        payload={
            "tool_call_id": str(call.id), "tool_code": call.tool_code,
            "tool_version": call.tool_version, "input_hash": call.input_hash,
            "approval_scope_hash": scope_hash,
            "approval_expires_at": call.approval_expires_at.isoformat(), "reason": reason,
        },
    ))
    if not approved:
        await resume_parent_after_tool_call(session, call.id)
    else:
        await session.commit()
    await session.refresh(call)
    return call


async def claim_tool_call(
    session: AsyncSession, worker_id: str = "orgos:tool-worker"
) -> AgentToolCall | None:
    statement = select(AgentToolCall).where(AgentToolCall.status == "queued")
    if not settings.sandbox_python_enabled or not settings.sandbox_signing_private_key:
        statement = statement.where(AgentToolCall.tool_code != "python_sandbox")
    call = await session.scalar(
        statement.order_by(AgentToolCall.created_at)
        .with_for_update(skip_locked=True)
        .limit(1)
    )
    if call is None:
        return None
    run = await session.scalar(
        select(AgentRun).where(
            AgentRun.id == call.run_id,
            AgentRun.organization_id == call.organization_id,
        ).with_for_update()
    )
    try:
        if run is not None:
            await assert_worker_identity_active(run, session)
        else:
            raise WorkerDelegationError("Parent execution run is missing.")
    except WorkerDelegationRevoked:
        call.status = "cancelled"
        call.completed_at = datetime.now(UTC)
        call.error_code = "worker_delegation_revoked"
        call.error_message = "The initiating execution delegation was revoked."
        session.add(AgentRunEvent(
            organization_id=call.organization_id,
            run_id=call.run_id,
            event_type="tool.call_cancelled",
            payload={"tool_call_id": str(call.id), "error_code": call.error_code},
        ))
        session.add(AuditEvent(
            organization_id=call.organization_id,
            actor_type="system",
            actor_id="system:tool-worker",
            action="tool_call.cancelled",
            aggregate_type="agent_run",
            aggregate_id=call.run_id,
            payload={"tool_call_id": str(call.id), "reason": "worker_delegation_revoked"},
        ))
        await session.commit()
        return None
    except WorkerDelegationError:
        call.status = "failed"
        call.completed_at = datetime.now(UTC)
        call.error_code = "worker_delegation_invalid"
        call.error_message = "The initiating identity delegation is missing, invalid, or expired."
        await session.commit()
        return None
    if (
        run is None
        or run.status not in {"running", "awaiting_tool_result"}
        or run.cancel_requested_at is not None
        or run.delegation_revoked_at is not None
    ):
        call.status = "cancelled"
        call.completed_at = datetime.now(UTC)
        call.error_code = "parent_run_not_running"
        call.error_message = "Parent Agent run is no longer active."
        await session.commit()
        return None
    now = datetime.now(UTC)
    call.status = "running"
    call.started_at = call.started_at or now
    call.lease_owner = worker_id
    call.lease_generation += 1
    call.lease_heartbeat_at = now
    call.lease_expires_at = now + timedelta(seconds=settings.tool_lease_seconds)
    await session.commit()
    await session.refresh(call)
    return call


async def renew_tool_call_lease(
    session: AsyncSession,
    call_id: UUID,
    worker_id: str,
    lease_generation: int,
) -> bool:
    call = await session.scalar(
        select(AgentToolCall).where(
            AgentToolCall.id == call_id,
            AgentToolCall.status == "running",
            AgentToolCall.lease_owner == worker_id,
            AgentToolCall.lease_generation == lease_generation,
            AgentToolCall.lease_expires_at > datetime.now(UTC),
        ).with_for_update()
    )
    if call is None:
        return False
    now = datetime.now(UTC)
    call.lease_heartbeat_at = now
    call.lease_expires_at = now + timedelta(seconds=settings.tool_lease_seconds)
    await session.commit()
    return True


async def execute_tool_call(
    session: AsyncSession,
    call_id: UUID,
    worker_id: str | None = None,
    lease_generation: int | None = None,
) -> AgentToolCall:
    if worker_id is None:
        return await _execute_tool_call(session, call_id, worker_id, lease_generation)
    call = await session.scalar(select(AgentToolCall).where(AgentToolCall.id == call_id))
    if call is None:
        raise RuntimeError("Tool call is not claimed.")
    if (
        call.status != "running"
        or call.lease_owner != worker_id
        or call.lease_expires_at is None
        or call.lease_expires_at <= datetime.now(UTC)
        or (
            lease_generation is not None
            and call.lease_generation != lease_generation
        )
    ):
        raise RuntimeError("Worker does not own the active tool-call lease.")
    parent = await session.scalar(select(AgentRun).where(
        AgentRun.id == call.run_id,
        AgentRun.organization_id == call.organization_id,
    ).with_for_update())
    try:
        if parent is None:
            raise WorkerDelegationError("Parent execution run is missing.")
        actor = await assert_worker_identity_active(parent, session)
    except WorkerDelegationRevoked as exc:
        if (
            call.status != "running"
            or call.lease_owner != worker_id
            or (lease_generation is not None and call.lease_generation != lease_generation)
        ):
            raise RuntimeError(
                "Worker does not own the active tool-call lease."
            ) from exc
        call.status = "cancelled"
        call.completed_at = datetime.now(UTC)
        call.error_code = "worker_delegation_revoked"
        call.error_message = "The initiating execution delegation was revoked."
        session.add(AgentRunEvent(
            organization_id=call.organization_id,
            run_id=call.run_id,
            event_type="tool.call_cancelled",
            payload={"tool_call_id": str(call.id), "error_code": call.error_code},
        ))
        session.add(AuditEvent(
            organization_id=call.organization_id,
            actor_type="system",
            actor_id="system:tool-worker",
            action="tool_call.cancelled",
            aggregate_type="agent_run",
            aggregate_id=call.run_id,
            payload={"tool_call_id": str(call.id), "reason": "worker_delegation_revoked"},
        ))
        await session.commit()
        await session.refresh(call)
        return call
    except WorkerDelegationError as exc:
        if (
            call.status != "running"
            or call.lease_owner != worker_id
            or (lease_generation is not None and call.lease_generation != lease_generation)
        ):
            raise RuntimeError(
                "Worker does not own the active tool-call lease."
            ) from exc
        call.status = "failed"
        call.completed_at = datetime.now(UTC)
        call.error_code = "worker_delegation_invalid"
        call.error_message = "The initiating identity delegation is missing, invalid, or expired."
        session.add(AgentRunEvent(
            organization_id=call.organization_id,
            run_id=call.run_id,
            event_type="tool.call_failed",
            payload={"tool_call_id": str(call.id), "error_code": call.error_code},
        ))
        await session.commit()
        await session.refresh(call)
        return call
    with bind_worker_identity(actor):
        return await _execute_tool_call(session, call_id, worker_id, lease_generation)


async def _execute_tool_call(
    session: AsyncSession,
    call_id: UUID,
    worker_id: str | None = None,
    lease_generation: int | None = None,
) -> AgentToolCall:
    call = await session.scalar(
        select(AgentToolCall).where(AgentToolCall.id == call_id)
    )
    if call is None or call.status != "running":
        raise RuntimeError("Tool call is not claimed.")
    if worker_id is not None and (
        call.lease_owner != worker_id
        or call.lease_expires_at is None
        or call.lease_expires_at <= datetime.now(UTC)
        or (
            lease_generation is not None
            and call.lease_generation != lease_generation
        )
    ):
        raise RuntimeError("Worker does not own the active tool-call lease.")
    tool = await session.get(ToolDefinition, call.tool_code)
    parent = await session.scalar(select(AgentRun).where(
        AgentRun.id == call.run_id,
        AgentRun.organization_id == call.organization_id,
    ).with_for_update())
    grant = await session.scalar(select(AgentToolGrant).where(
        AgentToolGrant.organization_id == call.organization_id,
        AgentToolGrant.agent_id == call.agent_id,
        AgentToolGrant.tool_code == call.tool_code,
        AgentToolGrant.enabled.is_(True),
    ))
    sandbox_invocation = None
    try:
        if parent is None:
            raise WorkerDelegationError("Parent execution run is missing.")
        actor = await assert_worker_identity_active(parent, session)
        require_scoped_permission(
            actor, str(call.organization_id), "tool.invoke", str(call.agent_id)
        )
        if (
            parent.status not in {"running", "awaiting_tool_result"}
            or parent.cancel_requested_at is not None
        ):
            raise ValueError("Parent Agent run is no longer active.")
        if grant is None:
            raise ValueError("Agent tool grant was revoked before execution.")
        if call.requires_approval and (
            call.approved_at is None
            or not call.approved_by
            or call.approval_expires_at is None
            or call.approval_expires_at <= datetime.now(UTC)
            or grant is None
            or not call.approval_scope_hash
            or call.approval_scope_hash != _approval_scope_hash(call, grant)
        ):
            raise ValueError("Tool call requires a current approval bound to its exact execution scope.")
        if tool is None or not tool.enabled:
            raise ValueError("Tool is no longer enabled.")
        if tool.version != call.tool_version:
            raise ValueError("Tool version changed after the call was created.")
        if tool.side_effect_mode != call.side_effect_mode:
            raise ValueError("Tool side-effect policy changed after the call was created.")
        if tool.requires_approval and not call.requires_approval:
            raise ValueError("Tool now requires approval; the call must be recreated.")
        if _json_hash(call.input_json) != call.input_hash:
            raise ValueError("Tool input integrity check failed.")
        Draft202012Validator(tool.input_schema).validate(call.input_json)
        output_schema = call.output_schema_snapshot
        if not isinstance(output_schema, dict) or not output_schema:
            raise ValueError("Tool call has no immutable output-schema snapshot; recreate the call.")
        Draft202012Validator.check_schema(output_schema)
        if call.tool_code == "calculator":
            expression = call.input_json.get("expression")
            if not isinstance(expression, str):
                raise ValueError("expression must be a string.")
            result = {"value": _calculate(expression)}
        elif call.tool_code == "python_sandbox":
            if not settings.sandbox_python_enabled:
                raise ValueError("Python sandbox is disabled by server configuration.")
            code = call.input_json.get("code")
            if not isinstance(code, str) or not code.strip():
                raise ValueError("code must be a non-empty string.")
            subject_lock = await lock_identity_subject(
                session, actor.get("iss", "orgos"), actor["sub"], exclusive=False
            )
            envelope, envelope_payload = create_sandbox_envelope(
                actor, call, code, subject_lock.generation
            )
            invocation = SandboxInvocation(
                invocation_id=envelope_payload["invocation_id"],
                nonce_hash=identifier_digest(envelope_payload["nonce"]),
                organization_id=call.organization_id,
                agent_id=call.agent_id,
                run_id=call.run_id,
                tool_call_id=call.id,
                tool_code=call.tool_code,
                tool_version=call.tool_version,
                input_hash=envelope_payload["input_hash"],
                revocation_generation=subject_lock.generation,
                status="issued",
                expires_at=datetime.fromtimestamp(envelope_payload["exp"], UTC),
            )
            sandbox_invocation = invocation
            session.add(invocation)
            await session.commit()
            _crash_at_test_point("after_sandbox_invocation_issued")

            # Reacquire the parent and identity lock after the durable issuance record.
            # If revocation committed in the gap, the generation check rejects execution.
            parent = await session.scalar(
                select(AgentRun).where(
                    AgentRun.id == call.run_id,
                    AgentRun.organization_id == call.organization_id,
                ).with_for_update()
            )
            if parent is None:
                raise WorkerDelegationError("Parent execution run is missing.")
            actor = await assert_worker_identity_active(parent, session)
            current_lock = await lock_identity_subject(
                session, actor.get("iss", "orgos"), actor["sub"], exclusive=False
            )
            if current_lock.generation != envelope_payload["revocation_generation"]:
                raise WorkerDelegationRevoked(
                    "Identity was revoked after Sandbox invocation issuance."
                )
            if (
                parent.status not in {"running", "awaiting_tool_result"}
                or parent.cancel_requested_at is not None
                or parent.delegation_revoked_at is not None
            ):
                raise WorkerDelegationRevoked(
                    "Parent execution was cancelled before Sandbox process start."
                )

            transport = httpx.AsyncHTTPTransport(uds=settings.sandbox_socket_path)
            async with httpx.AsyncClient(
                transport=transport, base_url="http://sandbox", timeout=tool.timeout_seconds
            ) as client:
                response = await client.post(
                    "/execute", json={"code": code, "envelope": envelope}
                )
                response.raise_for_status()
                result = verify_sandbox_response(response.json(), envelope_payload)
            _crash_at_test_point("after_sandbox_response")
            invocation.status = "completed"
            invocation.completed_at = datetime.now(UTC)
            invocation.output_hash = hashlib.sha256(
                json.dumps(
                    result, ensure_ascii=False, sort_keys=True,
                    separators=(",", ":"), allow_nan=False,
                ).encode()
            ).hexdigest()
        else:
            raise ValueError("No executor is registered for this tool.")
        if not isinstance(result, dict):
            raise ValueError("Tool executor must return a JSON object.")
        Draft202012Validator(output_schema).validate(result)
        output = json.dumps(
            result, ensure_ascii=False, separators=(",", ":"), allow_nan=False
        ).encode()
        if len(output) > MAX_TOOL_OUTPUT_BYTES:
            raise ValueError("Tool output exceeds the 64 KB limit.")
        call.result_json = result
        call.output_hash = hashlib.sha256(output).hexdigest()
        call.status = "completed"
        call.completed_at = datetime.now(UTC)
        call.error_code = None
        call.error_message = None
    except WorkerDelegationRevoked:
        if sandbox_invocation is not None and sandbox_invocation.status == "issued":
            sandbox_invocation.status = "rejected"
            sandbox_invocation.completed_at = datetime.now(UTC)
        call.status = "cancelled"
        call.completed_at = datetime.now(UTC)
        call.error_code = "worker_delegation_revoked"
        call.error_message = "The initiating execution delegation was revoked."
    except WorkerDelegationError:
        if sandbox_invocation is not None and sandbox_invocation.status == "issued":
            sandbox_invocation.status = "rejected"
            sandbox_invocation.completed_at = datetime.now(UTC)
        call.status = "failed"
        call.completed_at = datetime.now(UTC)
        call.error_code = "worker_delegation_invalid"
        call.error_message = "The initiating identity delegation is invalid or expired."
    except HTTPException:
        if sandbox_invocation is not None and sandbox_invocation.status == "issued":
            sandbox_invocation.status = "rejected"
            sandbox_invocation.completed_at = datetime.now(UTC)
        call.status = "failed"
        call.completed_at = datetime.now(UTC)
        call.error_code = "worker_authorization_denied"
        call.error_message = "The delegated principal is not authorized to invoke this Tool."
    except (
        httpx.TimeoutException,
        httpx.ReadError,
        httpx.WriteError,
        httpx.RemoteProtocolError,
    ) as exc:
        if sandbox_invocation is not None and sandbox_invocation.status == "issued":
            sandbox_invocation.status = "unknown_outcome"
            sandbox_invocation.completed_at = datetime.now(UTC)
        call.status = "unknown_outcome"
        call.completed_at = datetime.now(UTC)
        call.error_code = (
            "tool_execution_timeout"
            if isinstance(exc, httpx.TimeoutException)
            else "tool_transport_outcome_unknown"
        )
        call.error_message = (
            "The downstream request may have been accepted, but no reliable response was "
            "received. Automatic replay is disabled pending operator reconciliation."
        )
        await ensure_tool_recovery_case(session, call, call.error_code)
    except httpx.HTTPStatusError as exc:
        if sandbox_invocation is not None and sandbox_invocation.status == "issued":
            sandbox_invocation.status = (
                "unknown_outcome" if exc.response.status_code >= 500 else "rejected"
            )
            sandbox_invocation.completed_at = datetime.now(UTC)
        if exc.response.status_code >= 500:
            call.status = "unknown_outcome"
            call.completed_at = datetime.now(UTC)
            call.error_code = "tool_downstream_server_error"
            call.error_message = (
                "The downstream service returned a server error. The external side-effect "
                "outcome cannot be confirmed; automatic replay is disabled."
            )
            await ensure_tool_recovery_case(session, call, call.error_code)
        else:
            call.status = "failed"
            call.completed_at = datetime.now(UTC)
            call.error_code = "tool_execution_failed"
            call.error_message = str(exc)[:2000]
    except (
        ValueError,
        ArithmeticError,
        SyntaxError,
        RecursionError,
        MemoryError,
        SchemaError,
        ValidationError,
        TypeError,
        httpx.HTTPError,
    ) as exc:
        if sandbox_invocation is not None and sandbox_invocation.status == "issued":
            sandbox_invocation.status = "failed"
            sandbox_invocation.completed_at = datetime.now(UTC)
        call.status = "failed"
        call.completed_at = datetime.now(UTC)
        call.error_code = "tool_execution_failed"
        call.error_message = str(exc)[:2000]
    if worker_id is not None:
        execution_status = call.status
        with session.no_autoflush:
            await session.refresh(
                call,
                attribute_names=["status", "lease_owner", "lease_generation", "lease_expires_at"],
            )
        if (
            call.status != "running"
            or call.lease_owner != worker_id
            or call.lease_generation != lease_generation
            or call.lease_expires_at is None
            or call.lease_expires_at <= datetime.now(UTC)
        ):
            raise RuntimeError("Tool execution lease was lost before result commit.")
        call.status = execution_status

    session.add(AgentRunEvent(
        organization_id=call.organization_id,
        run_id=call.run_id,
        event_type=f"tool.call_{call.status}",
        payload={
            "tool_call_id": str(call.id),
            "tool_code": call.tool_code,
            "output_hash": call.output_hash,
            "error_code": call.error_code,
        },
    ))
    actor_type, actor_id = current_actor_identity()
    session.add(AuditEvent(
        organization_id=call.organization_id,
        actor_type=actor_type,
        actor_id=actor_id,
        action=f"tool_call.{call.status}",
        aggregate_type="agent_run",
        aggregate_id=call.run_id,
        payload={
            "tool_call_id": str(call.id), "tool_code": call.tool_code,
            "tool_version": call.tool_version, "input_hash": call.input_hash,
            "output_hash": call.output_hash,
        },
    ))
    call.lease_owner = None
    call.lease_expires_at = None
    await session.commit()
    await session.refresh(call)
    return call


async def resume_parent_after_tool_call(
    session: AsyncSession, call_id: UUID
) -> bool:
    """Append one provider tool result and requeue its parent run exactly once."""
    call = await session.scalar(
        select(AgentToolCall).where(AgentToolCall.id == call_id).with_for_update()
    )
    if call is None or call.status not in {"completed", "failed", "rejected", "cancelled"}:
        return False
    parent = await session.scalar(
        select(AgentRun).where(
            AgentRun.id == call.run_id,
            AgentRun.organization_id == call.organization_id,
        ).with_for_update()
    )
    if (
        parent is None
        or parent.cancel_requested_at is not None
        or getattr(parent, "delegation_revoked_at", None) is not None
    ):
        return False
    try:
        await assert_worker_identity_active(parent, session)
    except WorkerDelegationError:
        parent.status = "cancelled"
        parent.completed_at = datetime.now(UTC)
        parent.error_code = "identity_revoked"
        parent.error_message = "The initiating identity was revoked before Agent continuation."
        session.add(AgentRunEvent(
            organization_id=parent.organization_id,
            run_id=parent.id,
            event_type="run.cancelled",
            payload={"reason": "identity_revoked_after_tool_completion"},
        ))
        session.add(AuditEvent(
            organization_id=parent.organization_id,
            actor_type="system",
            actor_id="system:tool-worker",
            action="execution_run.cancelled",
            aggregate_type="task",
            aggregate_id=parent.task_id,
            payload={"run_id": str(parent.id), "reason": "identity_revoked"},
        ))
        await session.commit()
        return False
    linked = await session.scalar(
        select(AgentRunEvent).where(
            AgentRunEvent.run_id == call.run_id,
            AgentRunEvent.event_type == "tool.call_linked",
            AgentRunEvent.payload["tool_call_id"].as_string() == str(call.id),
        ).order_by(AgentRunEvent.occurred_at.desc())
    )
    if linked is None:
        return False
    provider_call_id = linked.payload.get("provider_call_id")
    if not isinstance(provider_call_id, str) or not provider_call_id:
        return False
    already_recorded = await session.scalar(
        select(AgentRunEvent.id).where(
            AgentRunEvent.run_id == call.run_id,
            AgentRunEvent.event_type == "provider.tool_result",
            AgentRunEvent.payload["tool_call_id"].as_string() == str(call.id),
        )
    )
    if already_recorded is not None:
        if parent.status in {"awaiting_tool_result", "awaiting_tool_approval"}:
            parent.status = "queued"
            parent.next_attempt_at = None
            parent.lease_owner = None
            parent.lease_expires_at = None
            await session.commit()
        return True
    if call.status == "completed":
        result_payload = call.result_json or {}
    else:
        result_payload = {
            "error": call.error_code or call.status,
            "message": call.error_message or f"Tool call {call.status}.",
        }
    message = {
        "role": "tool",
        "tool_call_id": provider_call_id,
        "content": json.dumps(result_payload, ensure_ascii=False, separators=(",", ":")),
    }
    session.add(AgentRunEvent(
        organization_id=call.organization_id,
        run_id=call.run_id,
        event_type="provider.message",
        payload={"message": message, "attempt": parent.attempt_count},
        occurred_at=datetime.now(UTC),
    ))
    session.add(AgentRunEvent(
        organization_id=call.organization_id,
        run_id=call.run_id,
        event_type="provider.tool_result",
        payload={
            "tool_call_id": str(call.id),
            "provider_call_id": provider_call_id,
            "status": call.status,
        },
        occurred_at=datetime.now(UTC),
    ))
    if parent.status in {"awaiting_tool_result", "awaiting_tool_approval", "running"}:
        parent.status = "queued"
        parent.next_attempt_at = None
        parent.lease_owner = None
        parent.lease_expires_at = None
    session.add(AgentRunEvent(
        organization_id=call.organization_id,
        run_id=call.run_id,
        event_type="run.resumed_after_tool",
        payload={"tool_call_id": str(call.id), "tool_status": call.status},
        occurred_at=datetime.now(UTC),
    ))
    await session.commit()
    return True


async def recover_interrupted_tool_calls(session: AsyncSession) -> int:
    """Fail stale running calls as unknown-outcome; never replay a possibly side-effecting tool."""
    now = datetime.now(UTC)
    rows = await session.scalars(
        select(AgentToolCall)
        .where(
            AgentToolCall.status == "running",
            AgentToolCall.lease_expires_at.is_not(None),
            AgentToolCall.lease_expires_at < now,
        )
        .with_for_update(skip_locked=True)
        .limit(50)
    )
    recovered = list(rows.all())
    for call in recovered:
        call.lease_owner = None
        call.lease_expires_at = None
        if call.side_effect_mode == "pure":
            call.status = "queued"
            call.error_code = None
            call.error_message = None
            session.add(AgentRunEvent(
                organization_id=call.organization_id,
                run_id=call.run_id,
                event_type="tool.call_requeued",
                payload={
                    "tool_call_id": str(call.id),
                    "tool_code": call.tool_code,
                    "lease_generation": call.lease_generation,
                    "reason": "expired_pure_execution_lease",
                },
                occurred_at=now,
            ))
        else:
            call.status = "unknown_outcome"
            call.completed_at = now
            call.error_code = "tool_worker_interrupted"
            call.error_message = (
                "Worker stopped after claiming this call. Execution outcome is unknown; "
                "automatic replay is disabled for this side-effect mode."
            )
            await ensure_tool_recovery_case(
                session, call, "tool_worker_interrupted"
            )
            # A committed invocation record proves issuance, not receipt of its
            # result. If the Worker lease expires, the Sandbox may have run even
            # when the Worker never committed the response. Preserve that ambiguity.
            invocations = await session.scalars(
                select(SandboxInvocation).where(
                    SandboxInvocation.tool_call_id == call.id,
                    SandboxInvocation.status == "issued",
                ).with_for_update()
            )
            for invocation in invocations.all():
                invocation.status = "unknown_outcome"
                invocation.completed_at = now
            session.add(AgentRunEvent(
                organization_id=call.organization_id,
                run_id=call.run_id,
                event_type="tool.call_unknown_outcome",
                payload={
                    "tool_call_id": str(call.id),
                    "tool_code": call.tool_code,
                    "error_code": call.error_code,
                    "side_effect_mode": call.side_effect_mode,
                    "lease_generation": call.lease_generation,
                },
                occurred_at=now,
            ))
    if recovered:
        await session.commit()
    return len(recovered)


async def execute_tool_call_with_heartbeat(
    session_factory,
    call_id: UUID,
    worker_id: str,
    lease_generation: int,
) -> AgentToolCall:
    stop = asyncio.Event()

    async def heartbeat() -> None:
        while not stop.is_set():
            try:
                await asyncio.wait_for(
                    stop.wait(), timeout=settings.tool_lease_heartbeat_seconds
                )
                return
            except TimeoutError:
                async with session_factory() as heartbeat_session:
                    renewed = await renew_tool_call_lease(
                        heartbeat_session, call_id, worker_id, lease_generation
                    )
                if not renewed:
                    return

    heartbeat_task = asyncio.create_task(heartbeat())
    try:
        async with session_factory() as execution_session:
            return await execute_tool_call(
                execution_session, call_id, worker_id, lease_generation
            )
    finally:
        stop.set()
        await heartbeat_task
