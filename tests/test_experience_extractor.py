from orgos_api.experience_extractor import (
    ALLOWED_EVENTS,
    TERMINAL_RUN_OUTCOMES,
    _canonical_hash,
    sanitize_event_payload,
)


def test_extractor_allowlist_matches_persisted_run_event_names() -> None:
    assert {
        "run.created",
        "run.approved",
        "run.rejected",
        "run.cancelled",
        "run.cancel_requested",
        "run.delegation_revoked",
        "run.claimed",
        "run.completed",
        "run.failed",
        "run.retry_scheduled",
        "run.governance_deferred",
        "run.capacity_deferred",
        "run.waiting_for_tool",
        "run.resumed_after_tool",
        "tool.call_created",
        "tool.call_linked",
        "tool.call_approved",
        "tool.call_rejected",
        "tool.call_cancelled",
        "tool.call_completed",
        "tool.call_failed",
        "tool.call_unknown_outcome",
        "tool.call_requeued",
    }.issubset(ALLOWED_EVENTS)
    assert TERMINAL_RUN_OUTCOMES == {"completed", "failed", "cancelled", "rejected"}
    assert "provider.message" not in ALLOWED_EVENTS
    assert "provider.started" not in ALLOWED_EVENTS
    assert "provider.turn" not in ALLOWED_EVENTS
    assert "provider.tool_result" not in ALLOWED_EVENTS


def test_sanitizer_keeps_only_short_scalar_metadata() -> None:
    sanitized = sanitize_event_payload({
        "tool_code": "http.fetch",
        "input_hash": "a" * 64,
        "error_code": "timeout",
        "requires_approval": True,
        "approval_required": True,
        "tool_version": "v1",
        "attempt": 2,
        "provider_message": "private prompt and response",
        "tool_input": {"secret": "must not persist"},
        "oversized": "x" * 201,
        "nested": ["not", "allowed"],
        "non_finite": float("nan"),
    })

    assert sanitized == {
        "tool_code": "http.fetch",
        "input_hash": "a" * 64,
        "error_code": "timeout",
        "requires_approval": True,
        "approval_required": True,
        "tool_version": "v1",
        "attempt": 2,
    }


def test_canonical_hash_is_stable_and_rejects_non_finite_numbers() -> None:
    assert _canonical_hash({"b": 2, "a": 1}) == _canonical_hash({"a": 1, "b": 2})
    try:
        _canonical_hash({"confidence": float("nan")})
    except ValueError:
        pass
    else:
        raise AssertionError("non-finite numbers must not enter evidence hashes")


def test_sanitizer_handles_non_object_payload() -> None:
    assert sanitize_event_payload(None) == {}
    assert sanitize_event_payload(["unexpected"]) == {}
