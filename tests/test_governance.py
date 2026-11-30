from orgos_domain.governance import BudgetSnapshot, can_start_run, month_window


def test_paused_runtime_rejects_new_runs() -> None:
    allowed, reason = can_start_run(
        BudgetSnapshot(None, 0, 0, None, 5, 0, True),
        None,
    )
    assert not allowed
    assert "paused" in (reason or "").lower()


def test_monthly_budget_reserves_maximum_cost_for_active_runs() -> None:
    allowed, reason = can_start_run(
        BudgetSnapshot(100, 40, 50, 50, 5, 1, False),
        50,
    )
    assert not allowed
    assert "monthly" in (reason or "").lower()


def test_unpriced_history_blocks_monthly_budget_enforcement() -> None:
    allowed, reason = can_start_run(
        BudgetSnapshot(100, 0, 0, 50, 5, 0, False, unpriced_runs=1),
        50,
    )
    assert not allowed
    assert "unpriced" in (reason or "").lower()


def test_month_window_is_utc_and_calendar_aligned() -> None:
    from datetime import UTC, datetime

    start, end = month_window(datetime(2026, 11, 30, 20, 0, tzinfo=UTC))
    assert start == datetime(2026, 11, 1, 0, 0, tzinfo=UTC)
    assert end == datetime(2026, 12, 1, 0, 0, tzinfo=UTC)
