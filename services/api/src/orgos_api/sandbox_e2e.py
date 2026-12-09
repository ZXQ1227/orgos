"""Real PostgreSQL + Tool Worker + Sandbox security smoke harness.

Run inside the trusted tool-worker container after Compose has started.
This is intentionally an executable CI harness, not a unit-test substitute.
"""
# isort: off
import asyncio
import base64
import hashlib
import json
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import httpx
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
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
)
from orgos_api.sandbox_identity import create_sandbox_envelope, sandbox_input_hash
from orgos_api.tool_runtime import _approval_scope_hash
from orgos_api.worker_identity import create_worker_delegation, verify_worker_delegation
# isort: on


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


def _private_key() -> Ed25519PrivateKey:
    encoded = settings.sandbox_signing_private_key
    if not encoded:
        raise AssertionError("Tool Worker signing key is not configured")
    raw = base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))
    return Ed25519PrivateKey.from_private_bytes(raw)


def _signed(envelope: dict) -> dict:
    payload = envelope["payload"]
    signature = _private_key().sign(
        json.dumps(
            payload,
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
            allow_nan=False,
        ).encode()
    )
    return {
        "payload": payload,
        "signature": base64.urlsafe_b64encode(signature).decode().rstrip("="),
    }


async def _sandbox_post(client: httpx.AsyncClient, code: str, envelope: dict) -> httpx.Response:
    return await client.post("/execute", json={"code": code, "envelope": envelope})


async def verify_replay_after_restart() -> None:
    saved = Path("/tmp/orgos-sandbox-replay-probe.json")
    record = json.loads(saved.read_text())
    transport = httpx.AsyncHTTPTransport(uds=settings.sandbox_socket_path)
    async with httpx.AsyncClient(transport=transport, base_url="http://sandbox", timeout=10) as client:
        response = await _sandbox_post(client, record["code"], record["envelope"])
    assert response.status_code == 401, (
        f"Previously consumed invocation survived Sandbox restart incorrectly: {response.status_code}"
    )
    print(json.dumps({"result": "passed", "check": "persistent_replay_rejected_after_sandbox_restart"}))


async def main() -> None:
    if "--replay-after-restart" in sys.argv:
        await verify_replay_after_restart()
        return
    assert settings.sandbox_python_enabled, "SANDBOX_PYTHON_ENABLED must be true in this CI-only stack"
    assert settings.sandbox_signing_private_key, "Dedicated Sandbox private key missing"
    factory = get_session_factory()
    org_id, role_id, agent_id, task_id, run_id, call_id = (uuid4() for _ in range(6))
    actor = {
        "iss": "orgos",
        "sub": f"ci:sandbox-e2e:{uuid4()}",
        "actor_type": "service",
        "org_ids": [str(org_id)],
        "agent_ids": [str(agent_id)],
        "permissions": ["tool.invoke"],
    }

    # Create a real, fully-linked database execution record. The real tool-worker
    # process claims and executes this queued call; this harness never calls the
    # executor function itself.
    code = """import json, os, socket
result = {"uid": os.getuid(), "gid": os.getgid(),
          "socket_path_visible": os.path.exists("/run/orgos-sandbox/sandbox.sock"),
          "replay_db_visible": os.path.exists("/var/lib/orgos-sandbox/replay.sqlite3"),
          "env_keys": sorted(os.environ)}
network_blocked = False
try:
    socket.create_connection(("1.1.1.1", 53), timeout=1)
except OSError:
    network_blocked = True
else:
    raise RuntimeError("Sandbox unexpectedly reached the network")
result["network_blocked"] = network_blocked
assert result["uid"] != 0 and result["gid"] != 0
assert not result["socket_path_visible"] and not result["replay_db_visible"]
assert network_blocked
print(json.dumps(result, sort_keys=True))
"""
    async with factory() as session:
        role = Role(
            id=role_id, organization_id=org_id, name="CI Sandbox Role", code=f"ci-{role_id.hex[:8]}",
            responsibility="Run isolated CI security verification", authority_scope=["tool.invoke"],
            risk_ceiling="high",
        )
        organization = Organization(id=org_id, name="Sandbox E2E", slug=f"sandbox-e2e-{org_id.hex[:12]}")
        agent = AgentInstance(
            id=agent_id, organization_id=org_id, role_id=role_id,
            display_name="Sandbox E2E Agent", status="active", config={}, max_concurrency=1,
            dispatch_enabled=True,
        )
        task = Task(
            id=task_id, organization_id=org_id, title="Execute signed Sandbox E2E",
            description="CI-only task", status="running", risk_level="high",
            acceptance_criteria=[], required_capabilities=[],
        )
        session.add(organization)
        await session.flush()
        session.add(role)
        await session.flush()
        session.add(agent)
        await session.flush()
        session.add(task)
        await session.flush()

        run = AgentRun(
            id=run_id, organization_id=org_id, task_id=task_id, agent_id=agent_id,
            status="awaiting_tool_result", risk_level="high", action_hash="a" * 64,
            idempotency_key=f"sandbox-e2e-run-{run_id}", attempt_count=1, max_attempts=1,
        )
        payload, signature = create_worker_delegation(actor, run_id, org_id, agent_id)
        run.delegation_payload = payload
        run.delegation_signature = signature
        tool = await session.get(ToolDefinition, "python_sandbox")
        assert tool is not None
        tool.enabled = True
        tool.output_schema = OUTPUT_SCHEMA
        grant = AgentToolGrant(
            id=uuid4(), organization_id=org_id, agent_id=agent_id, tool_code="python_sandbox",
            enabled=True, granted_by="ci:sandbox-e2e", reason="Temporary CI E2E grant", revision=1,
        )
        call = AgentToolCall(
            id=call_id, organization_id=org_id, run_id=run_id, agent_id=agent_id,
            tool_code="python_sandbox", tool_version=tool.version, side_effect_mode="non_idempotent",
            idempotency_key=f"sandbox-e2e-call-{call_id}", input_json={"code": code},
            input_hash=hashlib.sha256(
                json.dumps({"code": code}, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
            ).hexdigest(),
            output_schema_snapshot=OUTPUT_SCHEMA, replay_policy_snapshot="manual_only",
            status="queued", risk_level="high", requires_approval=True,
            approved_by="ci:independent-reviewer", approved_at=datetime.now(UTC),
            approval_expires_at=datetime.now(UTC) + timedelta(minutes=10),
        )
        call.approval_scope_hash = _approval_scope_hash(call, grant)
        session.add_all([run, grant, call])
        await session.commit()

    # Wait for the separately running, real tool-worker service to claim and finish it.
    deadline = time.monotonic() + 30
    final_status = None
    while time.monotonic() < deadline:
        async with factory() as session:
            persisted = await session.get(AgentToolCall, call_id)
            final_status = persisted.status if persisted else None
            if final_status in {"completed", "failed", "cancelled", "unknown_outcome"}:
                break
        await asyncio.sleep(0.25)
    if final_status != "completed":
        async with factory() as session:
            stalled = await session.get(AgentToolCall, call_id)
            invocation_rows = await session.scalars(
                select(SandboxInvocation).where(SandboxInvocation.tool_call_id == call_id)
            )
            details = {
                "status": stalled.status if stalled else None,
                "lease_owner": stalled.lease_owner if stalled else None,
                "lease_expires_at": str(stalled.lease_expires_at) if stalled else None,
                "error_code": stalled.error_code if stalled else None,
                "error_message": stalled.error_message if stalled else None,
                "invocations": [
                    {"status": item.status, "invocation_id": item.invocation_id}
                    for item in invocation_rows.all()
                ],
            }
        raise AssertionError(
            f"Real Tool Worker did not complete Sandbox call: {final_status}; details={details}"
        )

    async with factory() as session:
        persisted = await session.get(AgentToolCall, call_id)
        invocation = await session.scalar(
            select(SandboxInvocation).where(SandboxInvocation.tool_call_id == call_id)
        )
        assert persisted and persisted.result_json
        assert invocation and invocation.status == "completed" and invocation.output_hash
        output = json.loads(persisted.result_json["stdout"])
        assert output["uid"] != 0 and output["gid"] != 0
        assert output["network_blocked"] is True
        assert output["socket_path_visible"] is False
        assert output["replay_db_visible"] is False
        env_keys = set(output["env_keys"])
        assert {"PATH", "PYTHONIOENCODING"} <= env_keys
        forbidden_env_fragments = ("secret", "token", "credential", "database", "api", "signing", "private")
        assert not any(
            fragment in key.lower()
            for key in env_keys
            for fragment in forbidden_env_fragments
        ), f"Sensitive environment variables leaked into Sandbox: {sorted(env_keys)}"

        # Build a fresh, correctly signed invocation for direct adversarial probes.
        parent = await session.get(AgentRun, run_id)
        delegated_actor = verify_worker_delegation(parent)
        probe_call = SimpleNamespace(
            organization_id=org_id, agent_id=agent_id, run_id=run_id, id=uuid4(),
            tool_code="python_sandbox", tool_version=tool.version,
        )
        probe_code = "print('signed probe')"
        valid_envelope, valid_payload = create_sandbox_envelope(
            delegated_actor, probe_call, probe_code, 0
        )

    transport = httpx.AsyncHTTPTransport(uds=settings.sandbox_socket_path)
    async with httpx.AsyncClient(transport=transport, base_url="http://sandbox", timeout=10) as client:
        # Valid signature succeeds, and the same envelope is rejected on replay.
        first = await _sandbox_post(client, probe_code, valid_envelope)
        assert first.status_code == 200, first.text
        Path("/tmp/orgos-sandbox-replay-probe.json").write_text(
            json.dumps({"code": probe_code, "envelope": valid_envelope})
        )
        replay = await _sandbox_post(client, probe_code, valid_envelope)
        assert replay.status_code == 401, f"Replay unexpectedly accepted: {replay.status_code}"

        # Race two identical signed invocations. SQLite BEGIN IMMEDIATE + unique
        # invocation/nonce constraints must permit exactly one execution.
        race_call = SimpleNamespace(
            organization_id=org_id, agent_id=agent_id, run_id=run_id, id=uuid4(),
            tool_code="python_sandbox", tool_version=tool.version,
        )
        race_envelope, _ = create_sandbox_envelope(
            delegated_actor, race_call, probe_code, 0
        )
        race_responses = await asyncio.gather(
            _sandbox_post(client, probe_code, race_envelope),
            _sandbox_post(client, probe_code, race_envelope),
        )
        assert sorted(response.status_code for response in race_responses) == [200, 401], (
            "Concurrent duplicate invocation did not produce exactly one accepted execution: "
            f"{[response.status_code for response in race_responses]}"
        )

        # Tampering any tenant or privilege claim without the signing key is rejected.
        for field, value in (
            ("organization_id", str(uuid4())),
            ("agent_id", str(uuid4())),
            ("effective_permissions", ["*"]),
            ("aud", "another-service"),
            ("tool_code", "admin_shell"),
        ):
            tampered = json.loads(json.dumps(valid_envelope))
            tampered["payload"][field] = value
            response = await _sandbox_post(client, probe_code, tampered)
            assert response.status_code == 401, f"Tampered {field} was accepted"

        # A valid signature over an expired claim is also rejected.
        expired_payload = dict(valid_payload)
        expired_payload["invocation_id"] = str(uuid4())
        expired_payload["audit_correlation_id"] = expired_payload["invocation_id"]
        expired_payload["nonce"] = str(uuid4())
        expired_payload["iat"] = int(time.time()) - 120
        expired_payload["exp"] = int(time.time()) - 60
        expired_payload["input_hash"] = sandbox_input_hash(probe_code)
        expired = _signed({"payload": expired_payload})
        response = await _sandbox_post(client, probe_code, expired)
        assert response.status_code == 401, "Expired signed envelope was accepted"

        # The signed input digest prevents changing code after authorization.
        fresh_envelope, _ = create_sandbox_envelope(
            delegated_actor, probe_call, probe_code, 0
        )
        response = await _sandbox_post(client, "print('changed after signing')", fresh_envelope)
        assert response.status_code == 401, "Input substitution was accepted"

    # Re-query the database after adversarial probes to prove the successful
    # Worker invocation remains the only completed persisted tool call.
    async with factory() as session:
        persisted = await session.get(AgentToolCall, call_id)
        invocation = await session.scalar(
            select(SandboxInvocation).where(SandboxInvocation.tool_call_id == call_id)
        )
        assert persisted.status == "completed"
        assert invocation.status == "completed"
        print(json.dumps({
            "result": "passed",
            "tool_call_id": str(call_id),
            "invocation_id": invocation.invocation_id,
            "uid": output["uid"],
            "gid": output["gid"],
            "checks": [
                "real_postgresql_tool_call",
                "real_tool_worker_claim_and_execute",
                "real_signed_sandbox_execution",
                "output_schema_and_database_persistence",
                "unprivileged_execution_identity",
                "no_network",
                "no_socket_or_replay_db_access_from_child",
                "replay_rejected",
                "concurrent_duplicate_only_one_execution",
                "cross_tenant_tamper_rejected",
                "permission_escalation_tamper_rejected",
                "wrong_audience_tamper_rejected",
                "tool_substitution_tamper_rejected",
                "expired_signed_envelope_rejected",
                "input_substitution_rejected",
            ],
        }, sort_keys=True))


if __name__ == "__main__":
    asyncio.run(main())
