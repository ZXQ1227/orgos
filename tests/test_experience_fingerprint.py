import pytest
from orgos_api.experience_fingerprint import (
    FINGERPRINT_VERSION,
    OCCURRENCE_OBSERVATION_SCHEMA_VERSION,
    canonical_experience_identity,
    canonical_sha256,
    fingerprint_v2,
    normalize_occurrence_observation,
    normalize_pattern_v2,
    occurrence_observation_hash,
)


def test_fingerprint_v2_golden_vector_execution_completed():
    pattern = normalize_pattern_v2(
        experience_type="execution_pattern",
        outcome="completed",
        tool_codes=["search", "summarize", "search"],
    )

    assert pattern == {
        "experience_type": "execution_pattern",
        "outcome": "completed",
        "tool_codes": ["search", "summarize"],
    }
    assert fingerprint_v2(pattern) == "02c8b8f7a03cce58d4216bbafbeac6e8c51f15b4ed65f96ef5ebaad6d28a771b"


def test_fingerprint_v2_is_order_independent_and_deduplicates_tool_codes():
    left = normalize_pattern_v2(
        experience_type="execution_pattern",
        outcome="completed",
        tool_codes=["b", "a", "b"],
    )
    right = normalize_pattern_v2(
        experience_type="execution_pattern",
        outcome="completed",
        tool_codes=["a", "b"],
    )

    assert left == right
    assert fingerprint_v2(left) == fingerprint_v2(right)


@pytest.mark.parametrize(
    ("experience_type", "outcome", "tool_codes"),
    [
        ("unknown", "completed", []),
        ([], "completed", []),
        ("execution_pattern", [], []),
        ("execution_pattern", "running", []),
        ("execution_pattern", "completed", [" search"]),
        ("execution_pattern", "completed", [""]),
        ("execution_pattern", "completed", ["x" * 129]),
    ],
)
def test_normalization_rejects_unsupported_or_noncanonical_values(
    experience_type, outcome, tool_codes
):
    with pytest.raises(ValueError):
        normalize_pattern_v2(
            experience_type=experience_type,
            outcome=outcome,
            tool_codes=tool_codes,
        )


def test_fingerprint_v2_rejects_non_normalized_payload():
    with pytest.raises(ValueError):
        fingerprint_v2({
            "experience_type": "execution_pattern",
            "outcome": "completed",
            "tool_codes": ["b", "a", "b"],
        })


def test_canonical_identity_includes_owner_actor_and_fingerprint_version():
    identity = canonical_experience_identity(
        organization_id="org-1",
        owner_issuer="https://issuer.example",
        owner_subject_id="subject-1",
        owner_actor_type="user",
        source_agent_id="agent-1",
        experience_type="execution_pattern",
        fingerprint="a" * 64,
    )

    assert identity == (
        "org-1",
        "https://issuer.example",
        "subject-1",
        "user",
        "agent-1",
        "execution_pattern",
        FINGERPRINT_VERSION,
        "a" * 64,
    )


def test_canonical_identity_rejects_noncanonical_owner_values():
    with pytest.raises(ValueError):
        canonical_experience_identity(
            organization_id="org-1",
            owner_issuer="issuer",
            owner_subject_id=" subject-1",
            owner_actor_type="user",
            source_agent_id="agent-1",
            experience_type="execution_pattern",
            fingerprint="a" * 64,
        )



def test_occurrence_observation_preserves_run_specific_counters_and_event_order():
    observation = normalize_occurrence_observation({
        "outcome": "failed",
        "attempt_count": 3,
        "retry_event_count": 2,
        "tool_codes": ["search", "summarize"],
        "failed_tool_event_count": 1,
        "event_types": ["tool.call_failed", "run.retry_scheduled", "run.failed"],
    })

    assert observation["attempt_count"] == 3
    assert observation["retry_event_count"] == 2
    assert observation["event_types"] == [
        "tool.call_failed",
        "run.retry_scheduled",
        "run.failed",
    ]
    assert len(canonical_sha256(observation)) == 64


def test_occurrence_observation_rejects_unallowlisted_fields():
    with pytest.raises(ValueError):
        normalize_occurrence_observation({
            "outcome": "completed",
            "attempt_count": 1,
            "retry_event_count": 0,
            "tool_codes": [],
            "failed_tool_event_count": 0,
            "event_types": [],
            "raw_prompt": "must never be persisted",
        })


@pytest.mark.parametrize(
    "observation",
    [
        {
            "outcome": "completed",
            "attempt_count": True,
            "retry_event_count": 0,
            "tool_codes": [],
            "failed_tool_event_count": 0,
            "event_types": [],
        },
        {
            "outcome": "completed",
            "attempt_count": 1,
            "retry_event_count": 0,
            "tool_codes": [],
            "failed_tool_event_count": 0,
            "event_types": ["x" * 101],
        },
        {
            "outcome": "completed",
            "attempt_count": 1,
            "retry_event_count": 0,
            "tool_codes": [],
            "failed_tool_event_count": 0,
            "event_types": ["run.completed"] * 100001,
        },
    ],
)
def test_occurrence_observation_rejects_invalid_or_unbounded_values(observation):
    with pytest.raises(ValueError):
        normalize_occurrence_observation(observation)



def test_occurrence_observation_bounds_event_sequence_and_records_truncation():
    observation = normalize_occurrence_observation({
        "outcome": "completed",
        "attempt_count": 1,
        "retry_event_count": 0,
        "tool_codes": [],
        "failed_tool_event_count": 0,
        "event_types": ["run.completed"] * 750,
    })

    assert len(observation["event_types"]) == 500
    assert observation["event_type_count"] == 750
    assert observation["event_types_truncated"] is True



def test_occurrence_observation_hash_is_bound_to_schema_version():
    observation = normalize_occurrence_observation({
        "outcome": "completed",
        "attempt_count": 1,
        "retry_event_count": 0,
        "tool_codes": ["search"],
        "failed_tool_event_count": 0,
        "event_types": ["run.completed"],
    })

    current_hash = occurrence_observation_hash(observation)
    explicit_hash = occurrence_observation_hash(
        observation,
        schema_version=OCCURRENCE_OBSERVATION_SCHEMA_VERSION,
    )
    legacy_hash = occurrence_observation_hash(observation, schema_version=0)

    assert current_hash == explicit_hash
    assert current_hash != legacy_hash



@pytest.mark.parametrize("schema_version", [-1, True, 1.5, "1"])
def test_occurrence_observation_hash_rejects_invalid_schema_version(schema_version):
    with pytest.raises(ValueError, match="schema_version"):
        occurrence_observation_hash({}, schema_version=schema_version)



def test_occurrence_observation_bounds_large_tool_code_sets_with_explicit_truncation():
    codes = [f"tool-{index:03d}" for index in range(300)]
    observation = normalize_occurrence_observation({
        "outcome": "completed",
        "attempt_count": 1,
        "retry_event_count": 0,
        "tool_codes": list(reversed(codes)),
        "failed_tool_event_count": 0,
        "event_types": [],
    })

    assert observation["tool_codes"] == sorted(codes)[:256]
    assert observation["tool_code_count"] == 300
    assert observation["tool_codes_truncated"] is True


def test_occurrence_observation_accepts_large_event_sequences_with_explicit_truncation():
    observation = normalize_occurrence_observation({
        "outcome": "completed",
        "attempt_count": 1,
        "retry_event_count": 0,
        "tool_codes": [],
        "failed_tool_event_count": 0,
        "event_types": ["run.completed"] * 10001,
    })

    assert len(observation["event_types"]) == 500
    assert observation["event_type_count"] == 10001
    assert observation["event_types_truncated"] is True
