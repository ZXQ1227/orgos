"""Versioned canonical identity and immutable observation helpers for CE-1.2.

Fingerprint v2 is used by the extraction Worker for new writes. Historical v1
fingerprints remain in their original namespace and are never silently rewritten.
"""
import hashlib
import json
from typing import Any

FINGERPRINT_VERSION = 2
OCCURRENCE_OBSERVATION_SCHEMA_VERSION = 1
_ALLOWED_EXPERIENCE_TYPES = {
    "execution_pattern",
    "tool_usage_pattern",
    "failure_pattern",
    "decision_pattern",
}
_ALLOWED_OUTCOMES = {"completed", "failed", "cancelled", "rejected"}


def canonical_json(value: Any) -> str:
    """Serialize JSON data deterministically; reject NaN/Infinity and non-JSON values."""
    return json.dumps(
        value,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    )


def canonical_sha256(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def normalize_pattern_v2(
    *,
    experience_type: str,
    outcome: str,
    tool_codes: list[str] | tuple[str, ...],
) -> dict[str, Any]:
    """Return only stable, allowlisted pattern semantics for Fingerprint v2."""
    if not isinstance(experience_type, str) or experience_type not in _ALLOWED_EXPERIENCE_TYPES:
        raise ValueError("Unsupported experience_type for Fingerprint v2")
    if not isinstance(outcome, str) or outcome not in _ALLOWED_OUTCOMES:
        raise ValueError("Unsupported terminal outcome for Fingerprint v2")
    if not isinstance(tool_codes, (list, tuple)):
        raise ValueError("tool_codes must be a list or tuple")

    normalized_codes = set()
    for code in tool_codes:
        if not isinstance(code, str) or not code or len(code) > 128:
            raise ValueError("tool_codes must contain non-empty strings up to 128 characters")
        if code.strip() != code:
            raise ValueError("tool_codes must not contain surrounding whitespace")
        normalized_codes.add(code)

    return {
        "experience_type": experience_type,
        "outcome": outcome,
        "tool_codes": sorted(normalized_codes),
    }


def normalize_occurrence_observation(value: dict[str, Any]) -> dict[str, Any]:
    """Validate and bound the allowlisted run observation payload."""
    if not isinstance(value, dict):
        raise ValueError("Occurrence observation must be an object")
    expected = {
        "outcome",
        "attempt_count",
        "retry_event_count",
        "tool_codes",
        "failed_tool_event_count",
        "event_types",
    }
    if set(value) != expected:
        raise ValueError("Occurrence observation has an unexpected schema")
    outcome = value["outcome"]
    if not isinstance(outcome, str) or outcome not in _ALLOWED_OUTCOMES:
        raise ValueError("Unsupported occurrence outcome")
    counters = {}
    for key in ("attempt_count", "retry_event_count", "failed_tool_event_count"):
        item = value[key]
        if isinstance(item, bool) or not isinstance(item, int) or item < 0:
            raise ValueError(f"{key} must be a non-negative integer")
        counters[key] = item

    tool_codes = value["tool_codes"]
    if not isinstance(tool_codes, list) or len(tool_codes) > 10000:
        raise ValueError("tool_codes must be a bounded list of at most 10000 entries")
    normalized_codes = set()
    for code in tool_codes:
        if not isinstance(code, str) or not code or len(code) > 128 or code.strip() != code:
            raise ValueError("Invalid occurrence tool code")
        normalized_codes.add(code)
    sorted_codes = sorted(normalized_codes)

    event_types = value["event_types"]
    if not isinstance(event_types, list) or len(event_types) > 100000:
        raise ValueError("event_types must be a bounded list of at most 100000 entries")
    for event_type in event_types:
        if not isinstance(event_type, str) or not event_type or len(event_type) > 100:
            raise ValueError("Invalid occurrence event type")
    return {
        "outcome": outcome,
        **counters,
        "tool_codes": sorted_codes[:256],
        "tool_code_count": len(sorted_codes),
        "tool_codes_truncated": len(sorted_codes) > 256,
        "event_types": event_types[:500],
        "event_type_count": len(event_types),
        "event_types_truncated": len(event_types) > 500,
    }

def occurrence_observation_hash(
    observation: dict[str, Any],
    *,
    schema_version: int = OCCURRENCE_OBSERVATION_SCHEMA_VERSION,
) -> str:
    """Hash an observation together with its explicit schema version."""
    if isinstance(schema_version, bool) or not isinstance(schema_version, int) or schema_version < 0:
        raise ValueError("schema_version must be a non-negative integer")
    return canonical_sha256({
        "schema_version": schema_version,
        "observation": observation,
    })


def fingerprint_v2(pattern: dict[str, Any]) -> str:
    """Hash a normalized pattern payload, excluding owner and occurrence identifiers."""
    expected = {"experience_type", "outcome", "tool_codes"}
    if not isinstance(pattern, dict) or set(pattern) != expected:
        raise ValueError("Fingerprint v2 requires the exact normalized pattern schema")
    normalized = normalize_pattern_v2(
        experience_type=pattern["experience_type"],
        outcome=pattern["outcome"],
        tool_codes=pattern["tool_codes"],
    )
    if normalized != pattern:
        raise ValueError("Pattern is not in canonical normalized form")
    return canonical_sha256({"fingerprint_version": FINGERPRINT_VERSION, "pattern": normalized})


def canonical_experience_identity(
    *,
    organization_id: str,
    owner_issuer: str,
    owner_subject_id: str,
    owner_actor_type: str,
    source_agent_id: str,
    experience_type: str,
    fingerprint: str,
) -> tuple[str, str, str, str, str, str, int, str]:
    """Build the owner-scoped identity tuple; never use display names or labels."""
    fields = {
        "organization_id": organization_id,
        "owner_issuer": owner_issuer,
        "owner_subject_id": owner_subject_id,
        "owner_actor_type": owner_actor_type,
        "source_agent_id": source_agent_id,
        "experience_type": experience_type,
        "fingerprint": fingerprint,
    }
    for name, value in fields.items():
        if not isinstance(value, str) or not value or len(value) > 255 or value.strip() != value:
            raise ValueError(f"{name} must be a non-empty canonical string")
    if experience_type not in _ALLOWED_EXPERIENCE_TYPES:
        raise ValueError("Unsupported experience_type for canonical identity")
    if len(fingerprint) != 64 or any(ch not in "0123456789abcdef" for ch in fingerprint):
        raise ValueError("fingerprint must be a lowercase SHA-256 hex digest")
    return (
        organization_id,
        owner_issuer,
        owner_subject_id,
        owner_actor_type,
        source_agent_id,
        experience_type,
        FINGERPRINT_VERSION,
        fingerprint,
    )
