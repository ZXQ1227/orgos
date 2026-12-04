from __future__ import annotations

import pytest
from orgos_api.experience_candidate import (
    canonical_candidate_proposal_hash,
    canonical_candidate_proposal_json,
)


def test_candidate_proposal_hash_is_independent_of_object_key_order() -> None:
    first = {"name": "Evidence summary", "steps": [{"kind": "inspect", "input": {"b": 2, "a": 1}}]}
    second = {"steps": [{"input": {"a": 1, "b": 2}, "kind": "inspect"}], "name": "Evidence summary"}

    assert canonical_candidate_proposal_json(first) == canonical_candidate_proposal_json(second)
    assert canonical_candidate_proposal_hash(first) == canonical_candidate_proposal_hash(second)


def test_candidate_proposal_hash_preserves_ordered_steps() -> None:
    first = {"steps": [{"kind": "inspect"}, {"kind": "summarize"}]}
    second = {"steps": [{"kind": "summarize"}, {"kind": "inspect"}]}

    assert canonical_candidate_proposal_hash(first) != canonical_candidate_proposal_hash(second)


@pytest.mark.parametrize("proposal", [None, [], "not-an-object", 1])
def test_candidate_proposal_requires_json_object(proposal: object) -> None:
    with pytest.raises(ValueError, match="JSON object"):
        canonical_candidate_proposal_json(proposal)  # type: ignore[arg-type]


def test_candidate_proposal_rejects_non_finite_numbers() -> None:
    with pytest.raises(ValueError, match="finite JSON"):
        canonical_candidate_proposal_json({"threshold": float("nan")})


def _valid_candidate_proposal() -> dict:
    return {
        "display_name": "Evidence summary",
        "purpose": "Summarize verified evidence for human review",
        "trigger_conditions": ["A case has verified evidence"],
        "required_inputs": [
            {
                "name": "case_id",
                "data_type": "string",
                "required": True,
                "description": "Stable case identifier",
            }
        ],
        "steps": [
            {"kind": "instruction", "description": "Review the linked evidence references"},
            {
                "kind": "tool_reference",
                "description": "Reference the read-only lookup tool",
                "tool_code": "evidence.lookup",
            },
            {"kind": "human_review", "description": "Require a human to confirm conclusions"},
        ],
        "allowed_tool_codes": ["evidence.lookup"],
        "expected_output": {
            "format": "json",
            "fields": [
                {
                    "name": "summary",
                    "data_type": "string",
                    "required": True,
                    "description": "Evidence summary for human review",
                }
            ],
        },
        "failure_modes": ["Evidence is unavailable"],
        "stop_conditions": ["Source integrity cannot be verified"],
        "escalation_conditions": ["Conflicting source records are found"],
        "limitations": ["Does not make enforcement decisions"],
        "excluded_scenarios": ["Unverified evidence"],
    }


def test_candidate_proposal_schema_accepts_bounded_inert_payload() -> None:
    from orgos_api.experience_schemas import SkillCandidateProposal

    proposal = SkillCandidateProposal.model_validate(_valid_candidate_proposal())
    assert proposal.steps[1].kind == "tool_reference"
    assert proposal.steps[1].tool_code == "evidence.lookup"


def test_candidate_proposal_schema_rejects_unallowlisted_tool_reference() -> None:
    from orgos_api.experience_schemas import SkillCandidateProposal

    payload = _valid_candidate_proposal()
    payload["steps"][1]["tool_code"] = "evidence.write"
    with pytest.raises(ValueError, match="allowed_tool_code"):
        SkillCandidateProposal.model_validate(payload)


def test_candidate_proposal_schema_rejects_executable_or_unknown_fields() -> None:
    from orgos_api.experience_schemas import SkillCandidateProposal

    payload = _valid_candidate_proposal()
    payload["steps"][0]["shell_command"] = "rm -rf /"
    with pytest.raises(ValueError):
        SkillCandidateProposal.model_validate(payload)


def test_candidate_proposal_schema_rejects_missing_tool_reference() -> None:
    from orgos_api.experience_schemas import SkillCandidateProposal

    payload = _valid_candidate_proposal()
    payload["steps"][1].pop("tool_code")
    with pytest.raises(ValueError, match="require a tool_code"):
        SkillCandidateProposal.model_validate(payload)


def test_candidate_proposal_schema_rejects_oversized_payload() -> None:
    from orgos_api.experience_schemas import SkillCandidateProposal

    payload = _valid_candidate_proposal()
    payload["purpose"] = "x" * 2000
    payload["steps"] = [
        {"kind": "instruction", "description": "x" * 2000}
        for _ in range(40)
    ]
    with pytest.raises(ValueError, match="64 KiB"):
        SkillCandidateProposal.model_validate(payload)



def test_candidate_proposal_rejects_unknown_nested_input_fields() -> None:
    from orgos_api.experience_schemas import SkillCandidateProposal

    payload = _valid_candidate_proposal()
    payload["required_inputs"][0]["shell_command"] = "unsafe"
    with pytest.raises(ValueError):
        SkillCandidateProposal.model_validate(payload)


def test_candidate_proposal_rejects_duplicate_input_and_output_fields() -> None:
    from orgos_api.experience_schemas import SkillCandidateProposal

    payload = _valid_candidate_proposal()
    payload["required_inputs"].append(dict(payload["required_inputs"][0]))
    with pytest.raises(ValueError, match="input field names must be unique"):
        SkillCandidateProposal.model_validate(payload)

    payload = _valid_candidate_proposal()
    payload["expected_output"]["fields"].append(
        dict(payload["expected_output"]["fields"][0])
    )
    with pytest.raises(ValueError, match="output field names must be unique"):
        SkillCandidateProposal.model_validate(payload)


def test_candidate_proposal_rejects_unbounded_output_schema_keywords() -> None:
    from orgos_api.experience_schemas import SkillCandidateProposal

    payload = _valid_candidate_proposal()
    payload["expected_output"]["fields"][0]["$ref"] = "https://example.invalid/schema"
    with pytest.raises(ValueError):
        SkillCandidateProposal.model_validate(payload)


def test_candidate_proposal_requires_declared_json_output_fields() -> None:
    from orgos_api.experience_schemas import SkillCandidateProposal

    payload = _valid_candidate_proposal()
    payload["expected_output"]["fields"] = []
    with pytest.raises(ValueError, match="at least one declared field"):
        SkillCandidateProposal.model_validate(payload)
