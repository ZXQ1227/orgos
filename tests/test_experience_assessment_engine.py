import pytest

from orgos_api.experience_assessment import (
    SCORING_POLICY_VERSION,
    build_occurrence_set_snapshot,
    evaluate_experience_quality,
)
from orgos_api.experience_fingerprint import occurrence_observation_hash


def _occurrence(identifier="occ-1", run="run-1", outcome="completed"):
    observation = {
        "outcome": outcome, "attempt_count": 1, "retry_event_count": 0,
        "failed_tool_event_count": 0, "tool_codes": ["search"], "tool_code_count": 1,
        "tool_codes_truncated": False,
        "event_types": ["run.completed" if outcome == "completed" else f"run.{outcome}"],
        "event_type_count": 1, "event_types_truncated": False,
    }
    return {
        "id": identifier, "source_run_id": run, "fingerprint_version": 2,
        "observation_schema_version": 1,
        "observation_hash": occurrence_observation_hash(observation, schema_version=1),
        "observation": observation,
    }


def _evidence(identifier="ev-1", occurrence="occ-1", source_type="agent_run",
              source_id="run-1", source_hash="a" * 64, status="verified"):
    return {
        "id": identifier, "occurrence_id": occurrence, "source_type": source_type,
        "source_id": source_id, "source_hash": source_hash, "verification_status": status,
    }


def _evaluate(occurrences=None, evidence=None):
    return evaluate_experience_quality(
        experience_version=3, content_hash="b" * 64, expected_outcome="completed",
        occurrences=occurrences if occurrences is not None else [_occurrence()],
        evidence=evidence if evidence is not None else [_evidence()],
    )


def test_occurrence_set_digest_is_order_independent_and_deduplicates_exact_rows():
    first, second = _occurrence("occ-1", "run-1"), _occurrence("occ-2", "run-2")
    first_evidence = _evidence("ev-1", "occ-1", "agent_run", "run-1")
    second_evidence = _evidence("ev-2", "occ-2", "agent_run_event", "event-2")
    left = build_occurrence_set_snapshot([first, second], [first_evidence, second_evidence])
    right = build_occurrence_set_snapshot(
        [second, first, first], [second_evidence, first_evidence, first_evidence]
    )
    assert left["occurrence_set_hash"] == right["occurrence_set_hash"]


def test_occurrence_set_digest_changes_when_evidence_snapshot_changes():
    original = build_occurrence_set_snapshot([_occurrence()], [_evidence()])
    changed = build_occurrence_set_snapshot([_occurrence()], [_evidence(source_hash="c" * 64)])
    assert original["occurrence_set_hash"] != changed["occurrence_set_hash"]


def test_assessment_is_deterministic_and_exposes_weighted_dimensions():
    first, second = _evaluate(), _evaluate()
    assert first == second
    assert first["score"] == 77
    assert first["dimension_scores_json"] == {
        "evidence_coverage": 100, "information_completeness": 100,
        "independent_recurrence": 20, "source_diversity": 25, "consistency": 100,
    }
    assert first["integrity_status"] == "verified"
    assert first["scoring_policy_version"] == SCORING_POLICY_VERSION


def test_failed_evidence_is_a_hard_failure_not_offset_by_high_dimensions():
    result = _evaluate(evidence=[_evidence(status="mismatch")])
    assert result["integrity_status"] == "failed"
    assert result["score"] == 0


def test_missing_or_unreferenced_evidence_marks_assessment_incomplete():
    assert _evaluate(evidence=[_evidence(status="missing")])["integrity_status"] == "incomplete"
    assert _evaluate(evidence=[])["integrity_status"] == "incomplete"


def test_contradictory_outcome_is_signaled():
    result = _evaluate(occurrences=[_occurrence(outcome="failed")])
    assert "outcome_mismatch" in {
        item["type"] for item in result["signals_json"]["contradictions"]
    }


def test_terminal_event_conflict_is_signaled():
    occurrence = _occurrence()
    occurrence["observation"]["event_types"] = ["run.failed"]
    occurrence["observation_hash"] = occurrence_observation_hash(
        occurrence["observation"], schema_version=1
    )
    result = _evaluate(occurrences=[occurrence])
    assert result["signals_json"]["contradictions"][0]["type"] == "terminal_event_conflict"


def test_conflicting_hashes_for_same_source_are_signaled():
    evidence = [
        _evidence("ev-1", "occ-1", "agent_run", "run-1", "a" * 64),
        _evidence("ev-2", "occ-1", "agent_run", "run-1", "c" * 64),
    ]
    result = _evaluate(evidence=evidence)
    assert "source_hash_conflict" in {
        item["type"] for item in result["signals_json"]["contradictions"]
    }


@pytest.mark.parametrize(
    ("occurrences", "evidence"),
    [
        ([], []),
        ([_occurrence()], [_evidence(occurrence="not-in-snapshot")]),
        ([_occurrence()], [_evidence(source_hash="bad")]),
        ([_occurrence()], [_evidence(status="unknown")]),
    ],
)
def test_assessment_rejects_invalid_snapshot_inputs(occurrences, evidence):
    with pytest.raises(ValueError):
        _evaluate(occurrences=occurrences, evidence=evidence)


def test_conflicting_duplicate_ids_are_rejected_but_exact_duplicates_are_idempotent():
    first = _occurrence()
    conflicting = _occurrence(outcome="failed")
    with pytest.raises(ValueError):
        build_occurrence_set_snapshot([first, conflicting], [_evidence()])


def test_distinct_occurrences_cannot_claim_the_same_source_run():
    with pytest.raises(ValueError, match="duplicate source Run"):
        build_occurrence_set_snapshot(
            [_occurrence("occ-1", "run-1"), _occurrence("occ-2", "run-1")],
            [_evidence("ev-1", "occ-1"), _evidence("ev-2", "occ-2", source_id="run-1")],
        )


def test_information_completeness_reflects_optional_count_and_truncation_metadata():
    occurrence = _occurrence()
    for field in (
        "tool_code_count", "tool_codes_truncated",
        "event_type_count", "event_types_truncated",
    ):
        occurrence["observation"].pop(field)
    occurrence["observation_hash"] = occurrence_observation_hash(
        occurrence["observation"], schema_version=1
    )
    result = _evaluate(occurrences=[occurrence])
    assert result["dimension_scores_json"]["information_completeness"] == 60


def test_conflicting_hashes_for_same_source_fail_evidence_integrity():
    evidence = [
        _evidence("ev-1", "occ-1", "agent_run", "run-1", "a" * 64),
        _evidence("ev-2", "occ-1", "agent_run", "run-1", "c" * 64),
    ]
    result = _evaluate(evidence=evidence)
    assert result["integrity_status"] == "failed"
    assert result["score"] == 0



def test_assessment_hash_is_stable_and_bound_to_scoring_policy_version():
    baseline = _evaluate()
    repeated = _evaluate()
    alternate_policy = evaluate_experience_quality(
        experience_version=3,
        content_hash="b" * 64,
        expected_outcome="completed",
        occurrences=[_occurrence()],
        evidence=[_evidence()],
        scoring_policy_version="ce1-quality-v2",
    )

    assert baseline["assessment_hash"] == repeated["assessment_hash"]
    assert baseline["assessment_hash"] != alternate_policy["assessment_hash"]
    assert baseline["score"] == alternate_policy["score"]
    assert baseline["dimension_scores_json"] == alternate_policy["dimension_scores_json"]
