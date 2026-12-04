"""Pure deterministic quality assessment for CE-1.2.3.

Inputs must come from owner-scoped database reads and trusted evidence
verification adapters. Never pass a client request as a trusted snapshot.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any

from orgos_api.experience_fingerprint import canonical_sha256, occurrence_observation_hash

ASSESSMENT_SCHEMA_VERSION = 1
SCORING_POLICY_VERSION = "ce1-quality-v1"
MAX_OCCURRENCES = 500
MAX_EVIDENCE_REFS = 2000
_DIMENSION_WEIGHTS = {
    "evidence_coverage": 30,
    "information_completeness": 20,
    "independent_recurrence": 20,
    "source_diversity": 10,
    "consistency": 20,
}
_ALLOWED_SOURCE_TYPES = {"agent_run", "agent_run_event", "agent_run_deliverable", "agent_tool_call"}
_ALLOWED_OUTCOMES = {"completed", "failed", "cancelled", "rejected"}
_TERMINAL_EVENT_OUTCOMES = {
    "run.completed": "completed",
    "run.failed": "failed",
    "run.cancelled": "cancelled",
    "run.rejected": "rejected",
}
_REQUIRED_OBSERVATION_FIELDS = {
    "outcome", "attempt_count", "retry_event_count",
    "failed_tool_event_count", "tool_codes", "event_types",
}


def _require_text(value: Any, field: str, *, max_length: int = 200) -> str:
    if not isinstance(value, str) or not value or value.strip() != value or len(value) > max_length:
        raise ValueError(f"{field} must be a non-empty canonical string")
    return value


def _require_hash(value: Any, field: str) -> str:
    value = _require_text(value, field, max_length=64)
    if len(value) != 64 or any(ch not in "0123456789abcdef" for ch in value):
        raise ValueError(f"{field} must be a lowercase SHA-256 digest")
    return value


def _unique_snapshots(items: list[dict[str, Any]], *, id_field: str, label: str) -> list[dict[str, Any]]:
    by_id: dict[str, dict[str, Any]] = {}
    for item in items:
        if not isinstance(item, dict):
            raise ValueError(f"{label} entries must be objects")
        item_id = _require_text(item.get(id_field), f"{label}.{id_field}")
        previous = by_id.get(item_id)
        if previous is not None and canonical_sha256(previous) != canonical_sha256(item):
            raise ValueError(f"Conflicting duplicate {label} identifier")
        by_id[item_id] = item
    return [by_id[key] for key in sorted(by_id)]


def _normalize_occurrence(item: dict[str, Any]) -> dict[str, Any]:
    expected = {
        "id", "source_run_id", "fingerprint_version",
        "observation_schema_version", "observation_hash", "observation",
    }
    if set(item) != expected:
        raise ValueError("Occurrence snapshot has an unexpected schema")
    normalized = dict(item)
    normalized["id"] = _require_text(item["id"], "occurrence.id")
    normalized["source_run_id"] = _require_text(item["source_run_id"], "occurrence.source_run_id")
    for field in ("fingerprint_version", "observation_schema_version"):
        value = item[field]
        supported_versions = {1, 2} if field == "fingerprint_version" else {1}
        if isinstance(value, bool) or not isinstance(value, int) or value not in supported_versions
            raise ValueError(f"occurrence.{field} is unsupported")
    normalized["observation_hash"] = _require_hash(item["observation_hash"], "occurrence.observation_hash")
    observation = item["observation"]
    if not isinstance(observation, dict) or not _REQUIRED_OBSERVATION_FIELDS <= set(observation):
        raise ValueError("Occurrence observation is incomplete")
    allowed = _REQUIRED_OBSERVATION_FIELDS | {
        "tool_code_count", "tool_codes_truncated",
        "event_type_count", "event_types_truncated",
    }
    if set(observation) - allowed:
        raise ValueError("Occurrence observation contains unallowlisted fields")
    if not isinstance(observation["outcome"], str) or observation["outcome"] not in _ALLOWED_OUTCOMES:
        raise ValueError("Occurrence observation has an unsupported outcome")
    for field in ("attempt_count", "retry_event_count", "failed_tool_event_count"):
        value = observation[field]
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"Occurrence observation {field} is invalid")
    for field, max_items, max_len in (("tool_codes", 256, 128), ("event_types", 500, 100)):
        values = observation[field]
        if not isinstance(values, list) or len(values) > max_items:
            raise ValueError(f"Occurrence observation {field} is invalid or unbounded")
        if any(not isinstance(value, str) or not value or len(value) > max_len for value in values):
            raise ValueError(f"Occurrence observation {field} contains invalid values")
    for count_field, values_field in (("tool_code_count", "tool_codes"), ("event_type_count", "event_types")):
        if count_field in observation:
            count = observation[count_field]
            if (
                isinstance(count, bool)
                or not isinstance(count, int)
                or count < len(observation[values_field])
            ):
                raise ValueError(f"Occurrence observation {count_field} is invalid")
    for truncated_field in ("tool_codes_truncated", "event_types_truncated"):
        if truncated_field in observation and not isinstance(observation[truncated_field], bool):
            raise ValueError(f"Occurrence observation {truncated_field} must be boolean")
    expected_hash = occurrence_observation_hash(
        observation, schema_version=item["observation_schema_version"]
    )
    if expected_hash != normalized["observation_hash"]:
        raise ValueError("Occurrence observation hash does not match its snapshot")
    return normalized


def _normalize_evidence(item: dict[str, Any]) -> dict[str, Any]:
    expected = {
        "id", "occurrence_id", "source_type", "source_id", "source_hash", "verification_status",
    }
    if set(item) != expected:
        raise ValueError("Evidence snapshot has an unexpected schema")
    normalized = dict(item)
    for field in ("id", "occurrence_id", "source_id"):
        normalized[field] = _require_text(item[field], f"evidence.{field}")
    if not isinstance(item["source_type"], str) or item["source_type"] not in _ALLOWED_SOURCE_TYPES:
        raise ValueError("Evidence has an unsupported source type")
    normalized["source_hash"] = _require_hash(item["source_hash"], "evidence.source_hash")
    if (
        not isinstance(item["verification_status"], str)
        or item["verification_status"] not in {"verified", "missing", "mismatch"}
    ):
        raise ValueError("Evidence verification status is invalid")
    return normalized


def build_occurrence_set_snapshot(
    occurrences: list[dict[str, Any]], evidence: list[dict[str, Any]]
) -> dict[str, Any]:
    """Normalize, deduplicate, bound, and hash the exact occurrence/evidence set."""
    if not isinstance(occurrences, list) or not 1 <= len(occurrences) <= MAX_OCCURRENCES:
        raise ValueError(f"occurrences must contain 1..{MAX_OCCURRENCES} entries")
    if not isinstance(evidence, list) or len(evidence) > MAX_EVIDENCE_REFS:
        raise ValueError(f"evidence must contain at most {MAX_EVIDENCE_REFS} entries")
    normalized_occurrences = [
        _normalize_occurrence(item)
        for item in _unique_snapshots(occurrences, id_field="id", label="occurrence")
    ]
    run_ids = [item["source_run_id"] for item in normalized_occurrences]
    if len(run_ids) != len(set(run_ids)):
        raise ValueError("Occurrence snapshot contains duplicate source Run identities")
    occurrence_ids = {item["id"] for item in normalized_occurrences}
    normalized_evidence = [
        _normalize_evidence(item)
        for item in _unique_snapshots(evidence, id_field="id", label="evidence")
    ]
    if any(item["occurrence_id"] not in occurrence_ids for item in normalized_evidence):
        raise ValueError("Evidence references an occurrence outside the assessment snapshot")
    snapshot = {"occurrences": normalized_occurrences, "evidence": normalized_evidence}
    snapshot["occurrence_set_hash"] = canonical_sha256(snapshot)
    return snapshot


def evaluate_experience_quality(
    *,
    experience_version: int,
    content_hash: str,
    expected_outcome: str,
    occurrences: list[dict[str, Any]],
    evidence: list[dict[str, Any]],
    scoring_policy_version: str = SCORING_POLICY_VERSION,
) -> dict[str, Any]:
    """Return a deterministic assessment; verification status is trusted internal input."""
    if (
        isinstance(experience_version, bool)
        or not isinstance(experience_version, int)
        or experience_version < 1
    ):
        raise ValueError("experience_version must be a positive integer")
    content_hash = _require_hash(content_hash, "content_hash")
    if not isinstance(expected_outcome, str) or expected_outcome not in _ALLOWED_OUTCOMES:
        raise ValueError("expected_outcome is unsupported")
    scoring_policy_version = _require_text(scoring_policy_version, "scoring_policy_version", max_length=80)

    snapshot = build_occurrence_set_snapshot(occurrences, evidence)
    occurrence_rows = snapshot["occurrences"]
    evidence_rows = snapshot["evidence"]
    occurrence_ids = {row["id"] for row in occurrence_rows}
    evidence_by_occurrence: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in evidence_rows:
        evidence_by_occurrence[row["occurrence_id"]].append(row)

    mismatch_evidence = [row for row in evidence_rows if row["verification_status"] == "mismatch"]
    missing_evidence = [row for row in evidence_rows if row["verification_status"] == "missing"]
    observed_source_hashes: dict[tuple[str, str], set[str]] = defaultdict(set)
    for row in evidence_rows:
        observed_source_hashes[(row["source_type"], row["source_id"])].add(row["source_hash"])
    conflicting_source_hashes = any(len(hashes) > 1 for hashes in observed_source_hashes.values())
    unreferenced_occurrences = [
        row["id"] for row in occurrence_rows if not evidence_by_occurrence.get(row["id"])
    ]
    if mismatch_evidence or conflicting_source_hashes:
        integrity_status = "failed"
    elif missing_evidence or unreferenced_occurrences or not evidence_rows:
        integrity_status = "incomplete"
    elif all(row["verification_status"] == "verified" for row in evidence_rows):
        integrity_status = "verified"
    else:
        integrity_status = "incomplete"

    covered = sum(
        1 for occurrence_id in occurrence_ids
        if any(row["verification_status"] == "verified" for row in evidence_by_occurrence[occurrence_id])
    )
    coverage = round(100 * covered / len(occurrence_rows))
    information_points = 0
    contradictions: list[dict[str, str]] = []
    for row in occurrence_rows:
        observation = row["observation"]
        optional_completeness_fields = {
            "tool_code_count", "tool_codes_truncated",
            "event_type_count", "event_types_truncated",
        }
        information_points += len(_REQUIRED_OBSERVATION_FIELDS & set(observation))
        information_points += len(optional_completeness_fields & set(observation))
        if observation["outcome"] != expected_outcome:
            contradictions.append({"type": "outcome_mismatch", "occurrence_id": row["id"]})
        for event_type in observation["event_types"]:
            event_outcome = _TERMINAL_EVENT_OUTCOMES.get(event_type)
            if event_outcome is not None and event_outcome != observation["outcome"]:
                contradictions.append({"type": "terminal_event_conflict", "occurrence_id": row["id"]})
    for source_identity, hashes in observed_source_hashes.items():
        if len(hashes) > 1:
            contradictions.append({"type": "source_hash_conflict", "source_type": source_identity[0]})
    contradictions = sorted(
        {canonical_sha256(item): item for item in contradictions}.values(),
        key=canonical_sha256,
    )

    information = (100 * information_points + (10 * len(occurrence_rows)) // 2) // (10 * len(occurrence_rows))
    recurrence = round(100 * min(len(occurrence_rows), 5) / 5)
    source_types = {
        row["source_type"] for row in evidence_rows if row["verification_status"] == "verified"
    }
    diversity = round(100 * min(len(source_types), 4) / 4)
    consistency = 0 if contradictions else 100
    dimensions = {
        "evidence_coverage": coverage,
        "information_completeness": information,
        "independent_recurrence": recurrence,
        "source_diversity": diversity,
        "consistency": consistency,
    }
    weights = {
        "evidence_coverage": 30,
        "information_completeness": 20,
        "independent_recurrence": 20,
        "source_diversity": 10,
        "consistency": 20,
    }
    weighted_score = sum(dimensions[key] * weight for key, weight in weights.items())
    # Explicit half-up rounding avoids Python banker-rounding at .5 boundaries.
    score = 0 if integrity_status == "failed" else (weighted_score + 50) // 100
    result = {
        "assessment_schema_version": ASSESSMENT_SCHEMA_VERSION,
        "scoring_policy_version": scoring_policy_version,
        "assessment_type": "deterministic",
        "experience_version": experience_version,
        "content_hash": content_hash,
        "occurrence_set_hash": snapshot["occurrence_set_hash"],
        "score": score,
        "dimension_scores_json": dimensions,
        "signals_json": {
            "contradictions": contradictions,
            "occurrence_count": len(occurrence_rows),
            "verified_evidence_count": sum(
                1 for row in evidence_rows if row["verification_status"] == "verified"
            ),
            "missing_evidence_count": len(missing_evidence),
            "unreferenced_occurrence_count": len(unreferenced_occurrences),
        },
        "evidence_snapshot_json": snapshot,
        "integrity_status": integrity_status,
    }
    result["assessment_hash"] = canonical_sha256(result)
    return result
