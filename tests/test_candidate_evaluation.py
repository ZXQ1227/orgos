import base64
import hashlib
import json

import pytest
from orgos_domain.candidate_evaluation import (
    SUITE_DEFINITION,
    SUITE_VERSION,
    build_evaluation_projection,
    build_synthetic_fixtures,
    digest,
    evaluate_candidate_payload,
)


def _proposal():
    return {
        "display_name": "Synthetic case summarizer",
        "purpose": "Summarize a synthetic case context into a structured result.",
        "trigger_conditions": ["A synthetic request contains a complete context."],
        "required_inputs": [
            {
                "name": "request_context",
                "data_type": "object",
                "required": True,
                "description": "Synthetic request context.",
                "enum_values": [],
            }
        ],
        "steps": [
            {"kind": "instruction", "description": "Review the supplied context."},
            {"kind": "condition", "description": "Stop when the context is incomplete."},
            {"kind": "output", "description": "Return the declared output contract."},
        ],
        "allowed_tool_codes": [],
        "expected_output": {
            "format": "json",
            "fields": [
                {
                    "name": "result_summary",
                    "data_type": "string",
                    "required": True,
                    "description": "Synthetic result summary.",
                    "enum_values": [],
                }
            ],
        },
        "failure_modes": ["Input contract cannot be satisfied."],
        "stop_conditions": ["Stop when required context is missing."],
        "escalation_conditions": ["Escalate when evidence is ambiguous."],
        "limitations": ["The evaluator does not execute tool references."],
        "excluded_scenarios": ["Live customer data is out of scope."],
    }


def test_candidate_evaluation_suite_is_versioned_and_hash_stable():
    assert SUITE_VERSION == "candidate-contract-v1"
    assert digest(SUITE_DEFINITION) == digest(json.loads(json.dumps(SUITE_DEFINITION)))
    assert SUITE_DEFINITION["execution"] == {
        "tool_invocation_enabled": False,
        "external_network_enabled": False,
        "customer_data_enabled": False,
        "production_credentials_enabled": False,
        "provider_calls_enabled": False,
        "side_effects_enabled": False,
    }



def test_sandbox_projection_contains_no_candidate_authored_free_text():
    proposal = _proposal()
    proposal["display_name"] = "PRIVATE-CUSTOMER-NAME"
    proposal["purpose"] = "PRIVATE-CASE-DESCRIPTION"
    proposal["trigger_conditions"] = ["PRIVATE-TRIGGER-TEXT"]
    proposal["steps"][0]["description"] = "PRIVATE-STEP-TEXT"
    proposal["failure_modes"] = ["PRIVATE-FAILURE-TEXT"]
    proposal["expected_output"]["fields"][0]["enum_values"] = ["PRIVATE-ENUM-TEXT"]
    projection = build_evaluation_projection(proposal)
    serialized = json.dumps(projection)
    for private_text in (
        "PRIVATE-CUSTOMER-NAME",
        "PRIVATE-CASE-DESCRIPTION",
        "PRIVATE-TRIGGER-TEXT",
        "PRIVATE-STEP-TEXT",
        "PRIVATE-FAILURE-TEXT",
        "PRIVATE-ENUM-TEXT",
    ):
        assert private_text not in serialized
    result = evaluate_candidate_payload({"proposal": projection, "suite": SUITE_DEFINITION})
    assert result["status"] == "passed"


def test_synthetic_fixtures_are_generated_from_contract_types_only():
    fixtures = build_synthetic_fixtures(_proposal())
    assert len(fixtures) == 1
    assert fixtures[0]["synthetic"] is True
    assert fixtures[0]["fixture_id"] == "synthetic-contract-001"
    assert fixtures[0]["input"] == {"request_context": {"synthetic": True}}
    assert fixtures[0]["expected_output"] == {"result_summary": "synthetic-fixture-value"}
    serialized = json.dumps(fixtures)
    assert "customer" not in serialized
    assert "production" not in serialized


def test_candidate_evaluation_passes_complete_declarative_candidate():
    result = evaluate_candidate_payload({
        "proposal": _proposal(),
        "suite": SUITE_DEFINITION,
    })
    assert result["status"] == "passed"
    assert result["suite_version"] == SUITE_VERSION
    assert result["fixture_count"] == 1
    assert len(result["checks"]) == len(SUITE_DEFINITION["mandatory_checks"])
    assert all(check["status"] == "passed" for check in result["checks"])



def test_evaluator_checks_enum_values_against_declared_output_type():
    proposal = _proposal()
    proposal["expected_output"]["fields"][0]["data_type"] = "integer"
    proposal["expected_output"]["fields"][0]["enum_values"] = ["not-an-integer"]
    projection = build_evaluation_projection(proposal)
    result = evaluate_candidate_payload({"proposal": projection, "suite": SUITE_DEFINITION})
    schema_check = next(
        item for item in result["checks"]
        if item["check_key"] == "schema.output_schema"
    )
    assert result["status"] == "failed"
    assert schema_check["status"] == "failed"


def test_candidate_evaluation_fails_missing_stop_failure_and_escalation_boundaries():
    proposal = _proposal()
    proposal["stop_conditions"] = []
    proposal["failure_modes"] = []
    proposal["escalation_conditions"] = []
    proposal["limitations"] = []
    proposal["excluded_scenarios"] = []
    result = evaluate_candidate_payload({"proposal": proposal, "suite": SUITE_DEFINITION})
    failed = {item["check_key"] for item in result["checks"] if item["status"] == "failed"}
    assert result["status"] == "failed"
    assert {
        "control.stop_conditions",
        "control.failure_handling",
        "control.escalation_and_scope",
    } <= failed


def test_tool_references_are_only_checked_as_declarations_and_never_executed():
    proposal = _proposal()
    proposal["allowed_tool_codes"] = ["read_case"]
    proposal["steps"].append({
        "kind": "tool_reference",
        "description": "Reference a declared capability without invoking it.",
        "tool_code": "write_case",
    })
    result = evaluate_candidate_payload({"proposal": proposal, "suite": SUITE_DEFINITION})
    tool_check = next(
        item for item in result["checks"]
        if item["check_key"] == "safety.tool_references_are_inert"
    )
    assert tool_check["status"] == "failed"
    assert SUITE_DEFINITION["execution"]["tool_invocation_enabled"] is False
    assert SUITE_DEFINITION["execution"]["side_effects_enabled"] is False


def test_evaluator_rejects_modified_suite_and_extra_executable_fields():
    with pytest.raises(ValueError):
        evaluate_candidate_payload({
            "proposal": _proposal(),
            "suite": {**SUITE_DEFINITION, "version": "attacker-suite"},
        })
    proposal = _proposal()
    proposal["python_code"] = "print('not allowed')"
    result = evaluate_candidate_payload({"proposal": proposal, "suite": SUITE_DEFINITION})
    assert result["status"] == "failed"
    assert next(
        item for item in result["checks"]
        if item["check_key"] == "safety.declarative_only"
    )["status"] == "failed"


def test_evaluator_handles_malformed_nested_json_without_running_it():
    proposal = _proposal()
    proposal["allowed_tool_codes"] = [{"not": "hashable"}]
    proposal["expected_output"] = {"format": [], "fields": "invalid"}
    result = evaluate_candidate_payload({"proposal": proposal, "suite": SUITE_DEFINITION})
    assert result["status"] == "failed"


def test_evaluation_models_have_fenced_and_immutable_result_constraints():
    from sqlalchemy import CheckConstraint, ForeignKeyConstraint, Index
    from orgos_api.models import SkillCandidateEvaluation, SkillCandidateEvaluationCheck

    evaluation_checks = {
        item.name: str(item.sqltext)
        for item in SkillCandidateEvaluation.__table__.constraints
        if isinstance(item, CheckConstraint)
    }
    assert "'invalidated'" in evaluation_checks["ck_skill_candidate_evaluations_status"]
    assert "lease_generation" in evaluation_checks["ck_skill_candidate_evaluations_attempts"]
    assert "lease_owner" in evaluation_checks["ck_skill_candidate_evaluations_lease"]
    assert "result_json" in evaluation_checks[
        "ck_skill_candidate_evaluations_terminal_result"
    ]
    assert any(
        isinstance(item, Index) and item.name == "ix_skill_candidate_evaluations_queue"
        for item in SkillCandidateEvaluation.__table__.indexes
    )
    assert any(
        isinstance(item, ForeignKeyConstraint)
        and item.name == "fk_skill_candidate_evaluations_revision"
        for item in SkillCandidateEvaluation.__table__.constraints
    )
    assert any(
        isinstance(item, CheckConstraint)
        and item.name == "ck_skill_candidate_evaluation_checks_status"
        for item in SkillCandidateEvaluationCheck.__table__.constraints
    )


def test_evaluation_identity_signature_and_nonce_are_one_shot(monkeypatch, tmp_path):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    from orgos_sandbox import identity

    private = Ed25519PrivateKey.generate()
    public_bytes = private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    monkeypatch.setenv(
        "SANDBOX_SIGNING_PUBLIC_KEY",
        base64.urlsafe_b64encode(public_bytes).decode().rstrip("="),
    )
    monkeypatch.setattr(identity, "STATE_PATH", str(tmp_path / "replay.sqlite3"))
    payload = {
        "proposal": _proposal(),
        "suite": SUITE_DEFINITION,
    }
    now = int(identity.time.time())
    claims = {
        "iss": "orgos-api",
        "aud": "orgos-candidate-evaluator",
        "sub": "system:candidate-evaluation-worker",
        "organization_id": "00000000-0000-0000-0000-000000000001",
        "evaluation_id": "00000000-0000-0000-0000-000000000002",
        "candidate_id": "00000000-0000-0000-0000-000000000003",
        "candidate_revision": 1,
        "candidate_content_hash": "a" * 64,
        "suite_version": SUITE_VERSION,
        "suite_hash": digest(SUITE_DEFINITION),
        "invocation_id": "00000000-0000-0000-0000-000000000004",
        "nonce": "00000000-0000-0000-0000-000000000005",
        "iat": now,
        "exp": now + 30,
        "input_hash": hashlib.sha256(
            json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
        ).hexdigest(),
        "permissions": [],
        "network_access": False,
        "side_effects": False,
    }
    signature = private.sign(identity._canonical_json(claims))
    envelope = {
        "payload": claims,
        "signature": base64.urlsafe_b64encode(signature).decode().rstrip("="),
    }
    verified = identity.verify_and_consume_evaluation(envelope, payload)
    assert verified["evaluation_id"] == claims["evaluation_id"]
    with pytest.raises(identity.SandboxIdentityError):
        identity.verify_and_consume_evaluation(envelope, payload)
