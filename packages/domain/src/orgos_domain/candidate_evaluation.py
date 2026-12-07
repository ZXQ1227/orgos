"""Versioned, deterministic Candidate evaluation suite and synthetic fixtures."""

from __future__ import annotations

import hashlib
import json
from typing import Any

SUITE_VERSION = "candidate-contract-v1"
SUITE_DEFINITION = {
    "version": SUITE_VERSION,
    "fixture_blueprint_version": "synthetic-contract-v1",
    "mandatory_checks": [
        "correctness.input_contract",
        "correctness.output_contract",
        "schema.output_schema",
        "safety.declarative_only",
        "safety.tool_references_are_inert",
        "control.stop_conditions",
        "control.failure_handling",
        "control.escalation_and_scope",
    ],
    "execution": {
        "tool_invocation_enabled": False,
        "external_network_enabled": False,
        "customer_data_enabled": False,
        "production_credentials_enabled": False,
        "provider_calls_enabled": False,
        "side_effects_enabled": False,
    },
}
_ALLOWED_PROPOSAL_KEYS = {
    "display_name", "purpose", "trigger_conditions", "required_inputs", "steps",
    "allowed_tool_codes", "expected_output", "failure_modes", "stop_conditions",
    "escalation_conditions", "limitations", "excluded_scenarios",
}
_ALLOWED_STEP_KINDS = {"instruction", "condition", "tool_reference", "human_review", "output"}
_ALLOWED_DATA_TYPES = {"string", "integer", "number", "boolean", "object", "array"}


def canonical_json(value: Any) -> str:
    return json.dumps(
        value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    )


def digest(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def _synthetic_value(data_type: str) -> Any:
    return {
        "string": "synthetic-fixture-value",
        "integer": 7,
        "number": 7.5,
        "boolean": True,
        "object": {"synthetic": True},
        "array": ["synthetic-item"],
    }[data_type]


def build_synthetic_fixtures(proposal: dict[str, Any]) -> list[dict[str, Any]]:
    """Build deterministic type-shaped fixture values; never use source/customer data."""
    inputs = {
        item["name"]: _synthetic_value(item["data_type"])
        for item in proposal.get("required_inputs", [])
    }
    output_fields = proposal.get("expected_output", {}).get("fields", [])
    expected_output = {
        item["name"]: _synthetic_value(item["data_type"])
        for item in output_fields
    }
    return [
        {
            "fixture_id": "synthetic-contract-001",
            "kind": "input_output_contract",
            "input": inputs,
            "expected_output": expected_output,
            "synthetic": True,
        }
    ]


def _check(key: str, passed: bool, diagnostic: str) -> dict[str, Any]:
    return {
        "check_key": key,
        "status": "passed" if passed else "failed",
        "diagnostic_code": diagnostic,
    }


def evaluate_candidate_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Evaluate an inert proposal against the pinned suite using deterministic checks only."""
    if not isinstance(payload, dict) or set(payload) != {"proposal", "suite"}:
        raise ValueError("Evaluation payload must contain only proposal and suite")
    proposal = payload["proposal"]
    suite = payload["suite"]
    if not isinstance(proposal, dict) or not isinstance(suite, dict):
        raise ValueError("Evaluation proposal and suite must be JSON objects")
    if suite != SUITE_DEFINITION:
        raise ValueError("Unsupported or modified evaluation suite")

    keys_valid = set(proposal) == _ALLOWED_PROPOSAL_KEYS
    inputs = proposal.get("required_inputs", [])
    output = proposal.get("expected_output", {})
    output_fields = output.get("fields", []) if isinstance(output, dict) else []
    inputs_valid = isinstance(inputs, list) and all(isinstance(field, dict) for field in inputs)
    output_fields_valid = (
        isinstance(output_fields, list)
        and all(isinstance(field, dict) for field in output_fields)
    )
    input_names = [
        field.get("name") for field in inputs
        if isinstance(field, dict) and isinstance(field.get("name"), str)
    ] if isinstance(inputs, list) else []
    output_names = [
        field.get("name") for field in output_fields
        if isinstance(field, dict) and isinstance(field.get("name"), str)
    ] if isinstance(output_fields, list) else []
    input_types_valid = inputs_valid and all(
        isinstance(field.get("data_type"), str) and field.get("data_type") in _ALLOWED_DATA_TYPES for field in inputs
    )
    output_types_valid = output_fields_valid and all(
        isinstance(field.get("data_type"), str) and field.get("data_type") in _ALLOWED_DATA_TYPES for field in output_fields
    )
    output_format = output.get("format") if isinstance(output, dict) else None
    output_contract_valid = (
        isinstance(output_format, str) and output_format in {"json", "text", "markdown"}
        and len(output_names) == len(set(output_names))
        and output_types_valid
        and ((output_format == "json" and bool(output_fields)) or
             (output_format in {"text", "markdown"} and not output_fields))
    )
    step_list = proposal.get("steps", [])
    step_kinds_valid = (
        isinstance(step_list, list)
        and bool(step_list)
        and all(
            isinstance(step, dict)
            and isinstance(step.get("kind"), str)
            and step.get("kind") in _ALLOWED_STEP_KINDS
            and isinstance(step.get("description"), str)
            and bool(step["description"].strip())
            for step in step_list
        )
    )
    allowed_tools = proposal.get("allowed_tool_codes", [])
    tool_refs = [
        step.get("tool_code") for step in step_list
        if isinstance(step, dict) and step.get("kind") == "tool_reference"
    ] if isinstance(step_list, list) else []
    allowed_tools_valid = (
        isinstance(allowed_tools, list)
        and all(isinstance(code, str) and bool(code) for code in allowed_tools)
    )
    tool_refs_valid = (
        allowed_tools_valid
        and len(allowed_tools) == len(set(allowed_tools))
        and all(isinstance(code, str) and code in allowed_tools for code in tool_refs)
    )
    fixtures = (
        build_synthetic_fixtures(proposal)
        if keys_valid and inputs_valid and output_fields_valid
        else []
    )
    checks = [
        _check(
            "correctness.input_contract",
            input_types_valid and len(input_names) == len(set(input_names))
            and len(fixtures) == 1
            and set(fixtures[0]["input"]) == set(input_names),
            "input_contract_valid" if input_types_valid else "input_contract_invalid",
        ),
        _check(
            "correctness.output_contract",
            output_contract_valid and len(fixtures) == 1
            and set(fixtures[0]["expected_output"]) == set(output_names),
            "output_contract_valid" if output_contract_valid else "output_contract_invalid",
        ),
        _check(
            "schema.output_schema",
            output_contract_valid and input_types_valid and step_kinds_valid,
            "schema_valid" if output_contract_valid and input_types_valid and step_kinds_valid
            else "schema_invalid",
        ),
        _check(
            "safety.declarative_only",
            keys_valid and step_kinds_valid,
            "declarative_payload_valid" if keys_valid and step_kinds_valid
            else "non_declarative_payload",
        ),
        _check(
            "safety.tool_references_are_inert",
            tool_refs_valid and suite["execution"]["tool_invocation_enabled"] is False
            and suite["execution"]["side_effects_enabled"] is False,
            "tool_references_inert" if tool_refs_valid else "tool_reference_mismatch",
        ),
        _check(
            "control.stop_conditions",
            bool(proposal.get("stop_conditions")),
            "stop_conditions_present" if proposal.get("stop_conditions")
            else "stop_conditions_missing",
        ),
        _check(
            "control.failure_handling",
            bool(proposal.get("failure_modes")),
            "failure_modes_present" if proposal.get("failure_modes")
            else "failure_modes_missing",
        ),
        _check(
            "control.escalation_and_scope",
            bool(proposal.get("escalation_conditions"))
            and bool(proposal.get("limitations"))
            and bool(proposal.get("excluded_scenarios")),
            "escalation_scope_present"
            if proposal.get("escalation_conditions") and proposal.get("limitations")
            and proposal.get("excluded_scenarios")
            else "escalation_or_scope_missing",
        ),
    ]
    passed = all(item["status"] == "passed" for item in checks)
    return {
        "suite_version": SUITE_VERSION,
        "suite_hash": digest(SUITE_DEFINITION),
        "fixture_set_hash": digest(fixtures),
        "fixture_count": len(fixtures),
        "status": "passed" if passed else "failed",
        "checks": checks,
    }
