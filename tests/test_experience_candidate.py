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


def _candidate_policy_payload(**overrides):
    from uuid import uuid4

    payload = {
        "organization_id": uuid4(),
        "version": "candidate-eligibility-v1",
        "status": "approved",
        "min_occurrences": 3,
        "min_score": 80,
        "allowed_scoring_policy_versions": ["ce1-quality-v1"],
        "created_by_issuer": "orgos",
        "created_by_subject_id": "policy-author",
        "approved_by_issuer": "orgos",
        "approved_by_subject_id": "policy-reviewer",
        "approved_by_actor_type": "human",
    }
    payload.update(overrides)
    return payload


def _candidate_eligibility_inputs(policy):
    organization_id = policy.organization_id
    return {
        "organization_id": organization_id,
        "owner_issuer": "orgos",
        "owner_subject_id": "experience-owner",
        "owner_actor_type": "human",
        "actor_issuer": "orgos",
        "actor_subject_id": "experience-owner",
        "actor_type": "human",
        "experience_status": "accepted",
        "experience_version": 4,
        "experience_content_hash": "a" * 64,
        "assessment_organization_id": organization_id,
        "assessment_experience_version": 4,
        "assessment_content_hash": "a" * 64,
        "assessment_hash": "c" * 64,
        "assessment_occurrence_set_hash": "b" * 64,
        "current_occurrence_set_hash": "b" * 64,
        "occurrence_count": 5,
        "assessment_score": 90,
        "assessment_integrity_status": "verified",
        "assessment_type": "deterministic",
        "scoring_policy_version": "ce1-quality-v1",
    }


def test_candidate_policy_is_fail_closed_when_unconfigured() -> None:
    from uuid import uuid4

    from orgos_api.experience_candidate_policy import evaluate_candidate_eligibility

    decision = evaluate_candidate_eligibility(
        None,
        organization_id=uuid4(),
        owner_issuer="orgos",
        owner_subject_id="owner",
        owner_actor_type="human",
        actor_issuer="orgos",
        actor_subject_id="owner",
        actor_type="human",
        experience_status="accepted",
        experience_version=1,
        experience_content_hash="a" * 64,
        assessment_organization_id=uuid4(),
        assessment_experience_version=1,
        assessment_content_hash="a" * 64,
        assessment_hash="c" * 64,
        assessment_occurrence_set_hash="b" * 64,
        current_occurrence_set_hash="b" * 64,
        occurrence_count=10,
        assessment_score=100,
        assessment_integrity_status="verified",
        assessment_type="deterministic",
        scoring_policy_version="ce1-quality-v1",
    )
    assert decision.eligible is False
    assert decision.policy_version is None
    assert decision.reason_codes == ("candidate_policy_unconfigured",)


def test_candidate_policy_requires_separate_human_approval() -> None:
    from orgos_api.experience_candidate_policy import CandidateEligibilityPolicy

    with pytest.raises(ValueError, match="cannot approve their own"):
        CandidateEligibilityPolicy.model_validate(
            _candidate_policy_payload(approved_by_subject_id="policy-author")
        )


@pytest.mark.parametrize("status", ["draft", "disabled"])
def test_candidate_policy_rejects_non_approved_policy(status: str) -> None:
    from orgos_api.experience_candidate_policy import (
        CandidateEligibilityPolicy,
        evaluate_candidate_eligibility,
    )

    policy = CandidateEligibilityPolicy.model_validate(
        _candidate_policy_payload(
            status=status,
            approved_by_issuer=None,
            approved_by_subject_id=None,
            approved_by_actor_type=None,
        )
    )
    decision = evaluate_candidate_eligibility(
        policy, **_candidate_eligibility_inputs(policy)
    )
    assert decision.eligible is False
    assert "candidate_policy_not_approved" in decision.reason_codes


def test_candidate_policy_accepts_only_explicitly_approved_matching_snapshot() -> None:
    from orgos_api.experience_candidate_policy import (
        CandidateEligibilityPolicy,
        evaluate_candidate_eligibility,
    )

    policy = CandidateEligibilityPolicy.model_validate(_candidate_policy_payload())
    decision = evaluate_candidate_eligibility(
        policy, **_candidate_eligibility_inputs(policy)
    )
    assert decision.eligible is True
    assert decision.policy_version == "candidate-eligibility-v1"
    assert decision.reason_codes == ()


@pytest.mark.parametrize(
    ("field", "value", "reason"),
    [
        ("experience_status", "archived", "experience_not_accepted"),
        ("assessment_experience_version", 3, "assessment_experience_version_stale"),
        ("assessment_content_hash", "c" * 64, "assessment_content_hash_stale"),
        ("current_occurrence_set_hash", "d" * 64, "assessment_occurrence_set_stale"),
        ("assessment_integrity_status", "incomplete", "assessment_integrity_not_verified"),
        ("occurrence_count", 2, "candidate_recurrence_below_policy"),
        ("assessment_score", 79, "candidate_quality_below_policy"),
        ("scoring_policy_version", "unknown-policy", "assessment_scoring_policy_not_allowed"),
        ("actor_subject_id", "another-user", "candidate_owner_mismatch"),
        ("actor_type", "service", "human_owner_and_actor_required"),
    ],
)
def test_candidate_policy_returns_stable_rejection_reasons(
    field: str, value: object, reason: str
) -> None:
    from orgos_api.experience_candidate_policy import (
        CandidateEligibilityPolicy,
        evaluate_candidate_eligibility,
    )

    policy = CandidateEligibilityPolicy.model_validate(_candidate_policy_payload())
    inputs = _candidate_eligibility_inputs(policy)
    inputs[field] = value
    decision = evaluate_candidate_eligibility(policy, **inputs)
    assert decision.eligible is False
    assert reason in decision.reason_codes


def test_candidate_policy_rejects_organization_scope_mismatch() -> None:
    from uuid import uuid4

    from orgos_api.experience_candidate_policy import (
        CandidateEligibilityPolicy,
        evaluate_candidate_eligibility,
    )

    policy = CandidateEligibilityPolicy.model_validate(_candidate_policy_payload())
    inputs = _candidate_eligibility_inputs(policy)
    inputs["organization_id"] = uuid4()
    decision = evaluate_candidate_eligibility(policy, **inputs)
    assert decision.eligible is False
    assert "candidate_policy_scope_mismatch" in decision.reason_codes



def test_candidate_policy_rejects_non_human_approver() -> None:
    from orgos_api.experience_candidate_policy import CandidateEligibilityPolicy

    with pytest.raises(ValueError, match="human approver"):
        CandidateEligibilityPolicy.model_validate(
            _candidate_policy_payload(approved_by_actor_type=None)
        )


def test_candidate_policy_rejects_malformed_assessment_hashes() -> None:
    from orgos_api.experience_candidate_policy import (
        CandidateEligibilityPolicy,
        evaluate_candidate_eligibility,
    )

    policy = CandidateEligibilityPolicy.model_validate(_candidate_policy_payload())
    inputs = _candidate_eligibility_inputs(policy)
    inputs["assessment_hash"] = "not-a-sha256"
    decision = evaluate_candidate_eligibility(policy, **inputs)
    assert decision.eligible is False
    assert "assessment_hash_invalid" in decision.reason_codes


def test_candidate_policy_rejects_occurrence_counts_outside_snapshot_bound() -> None:
    from orgos_api.experience_candidate_policy import (
        CandidateEligibilityPolicy,
        evaluate_candidate_eligibility,
    )

    policy = CandidateEligibilityPolicy.model_validate(_candidate_policy_payload())
    inputs = _candidate_eligibility_inputs(policy)
    inputs["occurrence_count"] = 501
    decision = evaluate_candidate_eligibility(policy, **inputs)
    assert decision.eligible is False
    assert "candidate_recurrence_below_policy" in decision.reason_codes
