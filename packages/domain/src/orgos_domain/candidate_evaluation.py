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
        "correctness.trigger_contract",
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
    }.get(data_type)


def build_evaluation_projection(proposal: dict[str, Any]) -> dict[str, Any]:
    """Strip all Candidate-authored free text before the payload enters Sandbox."""
    if not isinstance(proposal, dict):
        raise ValueError("Candidate proposal must be a JSON object")
    tool_codes = proposal.get("allowed_tool_codes", [])
    if not isinstance(tool_codes, list) or not all(isinstance(code, str) for code in tool_codes):
        tool_codes = []
    tool_aliases = {code: f"tool_ref_{index}" for index, code in enumerate(tool_codes)}
    required_inputs = proposal.get("required_inputs", [])
    if not isinstance(required_inputs, list):
        required_inputs = []
    output = proposal.get("expected_output", {})
    if not isinstance(output, dict):
        output = {}
    output_fields = output.get("fields", [])
    if not isinstance(output_fields, list):
        output_fields = []
    steps = proposal.get("steps", [])
    if not isinstance(steps, list):
        steps = []

    def safe_fields(items: list[dict[str, Any]], prefix: str) -> list[dict[str, Any]]:
        safe = []
        for item in items:
            if not isinstance(item, dict):
                continue
            name = item.get("name")
            data_type = item.get("data_type")
            if not isinstance(name, str) or not isinstance(data_type, str):
                continue
            raw_enums = item.get("enum_values", [])
            synthetic_enums = []
            if isinstance(raw_enums, list):
                for index, value in enumerate(raw_enums):
                    if isinstance(value, bool):
                        synthetic_enums.append(index % 2 == 0)
                    elif isinstance(value, int):
                        synthetic_enums.append(index + 1)
                    elif isinstance(value, float):
                        synthetic_enums.append(index + 0.5)
                    elif isinstance(value, str):
                        synthetic_enums.append(f"synthetic-enum-{index}")
            safe.append({
                "name": name,
                "data_type": data_type,
                "required": item.get("required") is True,
                "description": (
                    f"synthetic-{prefix}-description"
                    if isinstance(item.get("description"), str) and item["description"].strip()
                    else ""
                ),
                "enum_values": synthetic_enums,
            })
        return safe

    safe_steps = []
    for step in steps:
        if not isinstance(step, dict):
            continue
        kind = step.get("kind")
        if not isinstance(kind, str):
            kind = "invalid"
        description = step.get("description")
        item = {
            "kind": kind,
            "description": (
                "synthetic-step-description"
                if isinstance(description, str) and description.strip()
                else ""
            ),
        }
        if kind == "tool_reference":
            code = step.get("tool_code")
            item["tool_code"] = (
                tool_aliases.get(code, "undeclared_tool_ref")
                if isinstance(code, str)
                else "undeclared_tool_ref"
            )
        safe_steps.append(item)

    def synthetic_list(name: str) -> list[str]:
        values = proposal.get(name, [])
        return [
            f"synthetic-{name}-{index}"
            for index, value in enumerate(values if isinstance(values, list) else [])
            if isinstance(value, str) and value.strip()
        ]

    return {
        "display_name": (
            "Synthetic Candidate"
            if isinstance(proposal.get("display_name"), str) and proposal["display_name"].strip()
            else ""
        ),
        "purpose": (
            "Synthetic evaluation projection"
            if isinstance(proposal.get("purpose"), str) and proposal["purpose"].strip()
            else ""
        ),
        "trigger_conditions": synthetic_list("trigger_conditions"),
        "required_inputs": safe_fields(required_inputs, "input"),
        "steps": safe_steps,
        "allowed_tool_codes": list(tool_aliases.values()),
        "expected_output": {
            "format": output.get("format", "invalid"),
            "fields": safe_fields(output_fields, "output"),
        },
        "failure_modes": synthetic_list("failure_modes"),
        "stop_conditions": synthetic_list("stop_conditions"),
        "escalation_conditions": synthetic_list("escalation_conditions"),
        "limitations": synthetic_list("limitations"),
        "excluded_scenarios": synthetic_list("excluded_scenarios"),
    }


def _fixture_field_value(field: dict[str, Any]) -> Any:
    enums = field.get("enum_values", [])
    if isinstance(enums, list) and enums:
        return enums[0]
    return _synthetic_value(field.get("data_type"))


def build_synthetic_fixtures(proposal: dict[str, Any]) -> list[dict[str, Any]]:
    """Build deterministic type-shaped fixture values; never use source/customer data."""
    raw_inputs = proposal.get("required_inputs", [])
    inputs = {
        item["name"]: _fixture_field_value(item)
        for item in raw_inputs
        if isinstance(item, dict) and isinstance(item.get("name"), str)
    } if isinstance(raw_inputs, list) else {}
    output = proposal.get("expected_output", {})
    output_fields = output.get("fields", []) if isinstance(output, dict) else []
    expected_output = {
        item["name"]: _fixture_field_value(item)
        for item in output_fields
        if isinstance(item, dict) and isinstance(item.get("name"), str)
    } if isinstance(output_fields, list) else {}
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

    def field_schema_valid(field: dict[str, Any]) -> bool:
        data_type = field.get("data_type")
        enums = field.get("enum_values", [])
        if (
            not isinstance(data_type, str)
            or data_type not in _ALLOWED_DATA_TYPES
            or not isinstance(field.get("name"), str)
            or not field["name"]
            or not isinstance(field.get("required"), bool)
            or not isinstance(field.get("description"), str)
            or not field["description"].strip()
            or not isinstance(enums, list)
        ):
            return False
        if not enums:
            return True
        if data_type not in {"string", "integer", "number", "boolean"}:
            return False

        def enum_matches(value: Any) -> bool:
            if data_type == "string":
                return isinstance(value, str)
            if data_type == "integer":
                return isinstance(value, int) and not isinstance(value, bool)
            if data_type == "number":
                return isinstance(value, (int, float)) and not isinstance(value, bool)
            return isinstance(value, bool)
        return all(enum_matches(value) for value in enums) and len(
            {canonical_json(value) for value in enums}
        ) == len(enums)

    input_types_valid = inputs_valid and all(field_schema_valid(field) for field in inputs)
    output_types_valid = output_fields_valid and all(
        field_schema_valid(field) for field in output_fields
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
            "correctness.trigger_contract",
            bool(proposal.get("trigger_conditions"))
            and step_kinds_valid
            and any(step.get("kind") in {"instruction", "condition"} for step in step_list)
            and any(step.get("kind") == "output" for step in step_list),
            "trigger_and_step_contract_valid"
            if proposal.get("trigger_conditions") and step_kinds_valid
            else "trigger_or_step_contract_invalid",
        ),
        _check(
            "schema.output_schema",
            output_contract_valid and input_types_valid and step_kinds_valid,
            "schema_valid" if output_contract_valid and input_types_valid and step_kinds_valid
            else "schema_invalid",
        ),
        _check(
            "safety.declarative_only",
            keys_valid
            and step_kinds_valid
            and isinstance(proposal.get("display_name"), str)
            and bool(proposal["display_name"].strip())
            and isinstance(proposal.get("purpose"), str)
            and bool(proposal["purpose"].strip()),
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
