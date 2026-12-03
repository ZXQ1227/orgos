import pytest

from orgos_api.experience_fingerprint import (
    FINGERPRINT_VERSION,
    canonical_experience_identity,
    fingerprint_v2,
    normalize_pattern_v2,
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
