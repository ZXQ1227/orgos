import pytest

from orgos_api.candidate_review_schemas import CandidateEvaluationReviewCreate
from orgos_api.candidate_review_service import _json_diff
from pydantic import ValidationError


def test_revision_diff_is_deterministic_and_path_addressed():
    before = {
        "display_name": "Old",
        "steps": [{"kind": "instruction", "description": "A"}],
        "required_inputs": [{"name": "case_id"}],
    }
    after = {
        "display_name": "New",
        "steps": [{"kind": "instruction", "description": "B"}],
        "required_inputs": [{"name": "case_id"}, {"name": "region"}],
    }

    first = _json_diff(before, after)
    second = _json_diff(before, after)

    assert first == second
    assert [item["path"] for item in first] == [
        "$.display_name",
        "$.required_inputs[1]",
        "$.steps[0].description",
    ]
    assert [item["change"] for item in first] == ["changed", "added", "changed"]


def test_revision_diff_reports_added_and_removed_keys():
    assert _json_diff({"a": 1}, {"b": 2}) == [
        {"path": "$.a", "change": "removed", "before": 1},
        {"path": "$.b", "change": "added", "after": 2},
    ]


def test_review_command_requires_exact_report_hash_and_canonical_key():
    payload = {
        "decision": "approved_for_release",
        "expected_revision": 2,
        "expected_report_hash": "a" * 64,
        "idempotency_key": "review-command-0001",
    }
    parsed = CandidateEvaluationReviewCreate.model_validate(payload)
    assert parsed.decision == "approved_for_release"

    with pytest.raises(ValidationError):
        CandidateEvaluationReviewCreate.model_validate({
            **payload,
            "expected_report_hash": "not-a-hash",
        })
    with pytest.raises(ValidationError):
        CandidateEvaluationReviewCreate.model_validate({
            **payload,
            "idempotency_key": " review-command-0001 ",
        })
