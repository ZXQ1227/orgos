from orgos_domain.governance import RuntimeControlSnapshot, can_start_run


def test_paused_runtime_rejects_new_runs() -> None:
    allowed, reason = can_start_run(
        RuntimeControlSnapshot(max_active_runs=5, active_runs=0, paused=True),
    )
    assert not allowed
    assert "paused" in (reason or "").lower()


def test_active_run_limit_rejects_new_runs() -> None:
    allowed, reason = can_start_run(
        RuntimeControlSnapshot(max_active_runs=2, active_runs=2, paused=False),
    )
    assert not allowed
    assert "active-run limit" in (reason or "").lower()


def test_available_runtime_allows_new_runs() -> None:
    allowed, reason = can_start_run(
        RuntimeControlSnapshot(max_active_runs=5, active_runs=1, paused=False),
    )
    assert allowed
    assert reason is None
