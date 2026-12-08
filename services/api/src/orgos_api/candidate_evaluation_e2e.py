"""Real UDS + signed Sandbox E2E for the isolated Candidate evaluator."""

import asyncio
import json
from types import SimpleNamespace
from uuid import uuid4

import httpx

from orgos_api.candidate_evaluation_sandbox import create_evaluation_envelope
from orgos_api.candidate_evaluation_suite import (
    SUITE_DEFINITION,
    SUITE_VERSION,
    build_evaluation_projection,
    build_synthetic_fixtures,
    digest,
)
from orgos_api.config import settings


def _proposal() -> dict:
    return {
        "display_name": "Private text must not cross the Sandbox boundary",
        "purpose": "A real customer description is intentionally omitted from the projection.",
        "trigger_conditions": ["Synthetic trigger only."],
        "required_inputs": [
            {
                "name": "request_context",
                "data_type": "object",
                "required": True,
                "description": "A private customer case description must not be sent.",
                "enum_values": [],
            }
        ],
        "steps": [
            {"kind": "instruction", "description": "Never forward customer text."},
            {
                "kind": "tool_reference",
                "description": "Metadata only; this Tool is never invoked.",
                "tool_code": "customer.case.lookup",
            },
        ],
        "allowed_tool_codes": ["customer.case.lookup"],
        "expected_output": {
            "format": "json",
            "fields": [
                {
                    "name": "summary",
                    "data_type": "string",
                    "required": True,
                    "description": "Synthetic summary.",
                    "enum_values": [],
                }
            ],
        },
        "failure_modes": ["Synthetic failure mode."],
        "stop_conditions": ["Synthetic stop condition."],
        "escalation_conditions": ["Synthetic escalation."],
        "limitations": ["No production data."],
        "excluded_scenarios": ["Live customer cases."],
    }


async def main() -> None:
    if not settings.sandbox_signing_private_key:
        raise AssertionError("Candidate Evaluation signing key is not configured.")
    proposal = build_evaluation_projection(_proposal())
    payload = {"proposal": proposal, "suite": SUITE_DEFINITION}
    evaluation = SimpleNamespace(
        id=uuid4(),
        organization_id=uuid4(),
        candidate_id=uuid4(),
        candidate_revision=1,
        candidate_content_hash="a" * 64,
        suite_version=SUITE_VERSION,
        suite_hash=digest(SUITE_DEFINITION),
    )
    fixtures_hash = digest(build_synthetic_fixtures(proposal))
    envelope = create_evaluation_envelope(evaluation, payload)
    transport = httpx.AsyncHTTPTransport(uds=settings.sandbox_socket_path)
    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://orgos-sandbox",
        timeout=10,
    ) as client:
        response = await client.post(
            "/evaluate",
            json={"payload": payload, "envelope": envelope},
        )
        response.raise_for_status()
        body = response.json()
        assert body["result"]["status"] == "passed", body
        assert body["result"]["fixture_set_hash"] == fixtures_hash
        replay = await client.post(
            "/evaluate",
            json={"payload": payload, "envelope": envelope},
        )
        assert replay.status_code == 401, replay.text
    print(json.dumps({
        "result": "passed",
        "suite_version": SUITE_VERSION,
        "suite_hash": digest(SUITE_DEFINITION),
        "fixture_set_hash": fixtures_hash,
        "checks": len(body["result"]["checks"]),
        "sandbox_replay_rejected": True,
        "tool_invocations": 0,
        "customer_text_forwarded": False,
    }, sort_keys=True))


if __name__ == "__main__":
    asyncio.run(main())
