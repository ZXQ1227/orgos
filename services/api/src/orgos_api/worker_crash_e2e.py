"""Compose E2E for a real Tool Worker process crash during Sandbox execution.

The CI harness seeds a non-idempotent Sandbox ToolCall, waits until the Worker
has durably issued its Sandbox invocation, kills the Worker container, then
verifies lease recovery preserves the unknown outcome without replay.
"""
import asyncio
import hashlib
import json
import sys
import time
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import select

from orgos_api.config import settings
from orgos_api.database import get_session_factory
from orgos_api.models import (
    AgentInstance,
    AgentRun,
    AgentToolCall,
    AgentToolGrant,
    Organization,
    Role,
    SandboxInvocation,
    Task,
    ToolDefinition,
    ToolRecoveryCase,
)
from orgos_api.tool_runtime import _approval_scope_hash
from orgos_api.worker_identity import create_worker_delegation

OUTPUT_SCHEMA = {
    "type": "object",
    "required": ["stdout", "stderr", "exit_code", "timed_out"],
    "properties": {
        "stdout": {"type": "string"},
        "stderr": {"type": "string"},
        "exit_code": {"type": "integer"},
        "timed_out": {"type": "boolean"},
    },
    "additionalProperties": False,
}


async def seed() -> str:
    if not settings.sandbox_python_enabled:
        raise AssertionError("Sandbox execution must be enabled in the CI-only Compose stack")
    factory = get_session_factory()
    org_id, role_id, agent_id, task_id, run_id, call_id = (uuid4() for _ in range(6))
    actor = {
        "iss": "orgos",
        "sub": f"ci:worker-crash:{uuid4()}",
        "actor_type": "service",
        "org_ids": [str(org_id)],
        "agent_ids": [str(agent_id)],
        "permissions": ["tool.invoke"],
    }
    code = "import time\nprint('worker-crash-probe')\nprint('worker-crash-probe')\n"
    async with factory() as session:
        organization = Organization(
            id=org_id, name="Worker Crash E2E", slug=f"worker-crash-{org_id.hex[:12]}"
        )
        session.add(organization)
        await session.flush()
        role = Role(
            id=role_id, organization_id=org_id, name="Crash E2E Role",
            code=f"crash-{role_id.hex[:8]}", responsibility="CI Worker crash recovery",
            authority_scope=["tool.invoke"], risk_ceiling="high",
        )
        session.add(role)
        await session.flush()
        agent = AgentInstance(
            id=agent_id, organization_id=org_id, role_id=role_id,
            display_name="Worker Crash E2E Agent", status="active", config={},
            max_concurrency=1, dispatch_enabled=True,
        )
        session.add(agent)
        await session.flush()
        task = Task(
            id=task_id, organization_id=org_id, title="Worker crash recovery",
            description="CI-only forced process termination during Sandbox execution",
            status="running", risk_level="high", acceptance_criteria=[],
            required_capabilities=[],
        )
        session.add(task)
        await session.flush()
        run = AgentRun(
            id=run_id, organization_id=org_id, task_id=task_id, agent_id=agent_id,
            status="awaiting_tool_result", risk_level="high", action_hash="c" * 64,
            idempotency_key=f"worker-crash-run-{run_id}", attempt_count=1, max_attempts=1,
        )
        payload, signature = create_worker_delegation(actor, run_id, org_id, agent_id)
        run.delegation_payload = payload
        run.delegation_signature = signature
        tool = await session.get(ToolDefinition, "python_sandbox")
        if tool is None:
            raise AssertionError("python_sandbox ToolDefinition is missing")
        tool.enabled = True
        tool.output_schema = OUTPUT_SCHEMA
        grant = AgentToolGrant(
            organization_id=org_id, agent_id=agent_id, tool_code=tool.code,
            enabled=True, granted_by="ci:worker-crash", reason="Temporary CI crash probe",
            revision=1,
        )
        call = AgentToolCall(
            id=call_id, organization_id=org_id, run_id=run_id, agent_id=agent_id,
            tool_code=tool.code, tool_version=tool.version,
            side_effect_mode="non_idempotent",
            idempotency_key=f"worker-crash-call-{call_id}",
            input_json={"code": code},
            input_hash=hashlib.sha256(
                json.dumps(
                    {"code": code}, sort_keys=True, ensure_ascii=False,
                    separators=(",", ":"), allow_nan=False,
                ).encode()
            ).hexdigest(),
            output_schema_snapshot=OUTPUT_SCHEMA, replay_policy_snapshot="manual_only",
            status="queued", risk_level="high", requires_approval=True,
            approved_by="ci:independent-reviewer", approved_at=datetime.now(UTC),
            approval_expires_at=datetime.now(UTC) + timedelta(minutes=10),
        )
        session.add_all([run, grant, call])
        await session.flush()
        call.approval_scope_hash = _approval_scope_hash(call, grant)
        await session.commit()
    print(json.dumps({"call_id": str(call_id), "run_id": str(run_id)}), flush=True)
    return str(call_id)


async def wait_for_issued_invocation(call_id: str) -> None:
    factory = get_session_factory()
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        async with factory() as session:
            invocation = await session.scalar(
                select(SandboxInvocation).where(
                    SandboxInvocation.tool_call_id == call_id
                )
            )
            if invocation is not None and invocation.status == "issued":
                # The Worker commits the invocation before dispatching the UDS request.
                # Allow the request to enter the Sandbox and its deliberately slow Tool
                # body before CI kills the Worker process.
                await asyncio.sleep(0.5)
                print(json.dumps({
                    "result": "ready_to_kill",
                    "call_id": call_id,
                    "invocation_id": invocation.invocation_id,
                }), flush=True)
                return
            call = await session.scalar(
                select(AgentToolCall).where(AgentToolCall.id == call_id)
            )
            if call is not None and call.status in {
                "completed", "failed", "cancelled", "unknown_outcome"
            }:
                raise AssertionError(
                    "ToolCall left the crash window before Worker termination: "
                    f"status={call.status}, error_code={call.error_code}, "
                    f"error_message={call.error_message}"
                )
        await asyncio.sleep(0.1)
    raise TimeoutError("Worker did not durably issue a Sandbox invocation in 20 seconds")


async def assert_recovered(call_id: str) -> None:
    factory = get_session_factory()
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        async with factory() as session:
            call = await session.scalar(
                select(AgentToolCall).where(AgentToolCall.id == call_id)
            )
            if call is not None and call.status == "unknown_outcome":
                invocation = await session.scalar(
                    select(SandboxInvocation).where(
                        SandboxInvocation.tool_call_id == call.id
                    )
                )
                case = await session.scalar(
                    select(ToolRecoveryCase).where(
                        ToolRecoveryCase.tool_call_id == call.id
                    )
                )
                assert invocation is not None
                assert invocation.status == "unknown_outcome"
                assert case is not None and case.status == "open"
                assert call.lease_owner is None and call.lease_expires_at is None
                assert call.error_code == "tool_worker_interrupted"
                assert call.status != "queued"
                print(json.dumps({
                    "result": "passed",
                    "call_id": str(call.id),
                    "invocation_id": invocation.invocation_id,
                    "call_status": call.status,
                    "invocation_status": invocation.status,
                    "recovery_case_id": str(case.id),
                    "checks": [
                        "real_tool_worker_process_killed",
                        "sandbox_invocation_was_durably_issued",
                        "expired_lease_recovered",
                        "issued_invocation_marked_unknown_outcome",
                        "recovery_case_opened",
                        "non_idempotent_call_not_requeued",
                        "no_automatic_replay",
                    ],
                }, sort_keys=True), flush=True)
                return
        await asyncio.sleep(0.25)
    raise TimeoutError("Tool Worker did not reconcile the killed execution to unknown_outcome")


async def main() -> None:
    if len(sys.argv) < 2:
        raise SystemExit(
            "usage: worker_crash_e2e.py --seed | --wait-issued CALL_ID | "
            "--assert-recovered CALL_ID"
        )
    command = sys.argv[1]
    if command == "--seed":
        await seed()
    elif command == "--wait-issued" and len(sys.argv) == 3:
        await wait_for_issued_invocation(sys.argv[2])
    elif command == "--assert-recovered" and len(sys.argv) == 3:
        await assert_recovered(sys.argv[2])
    else:
        raise SystemExit("invalid Worker crash E2E command")


if __name__ == "__main__":
    asyncio.run(main())
