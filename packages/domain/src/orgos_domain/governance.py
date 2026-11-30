from dataclasses import dataclass
from datetime import UTC, datetime, timedelta


@dataclass(frozen=True)
class BudgetSnapshot:
    monthly_budget_micros: int | None
    spent_micros: int
    reserved_micros: int
    max_run_cost_micros: int | None
    max_active_runs: int
    active_runs: int
    paused: bool
    unpriced_runs: int = 0


def can_start_run(snapshot: BudgetSnapshot, estimated_run_cost_micros: int | None) -> tuple[bool, str | None]:
    if snapshot.paused:
        return False, "Organization runtime is paused."
    if snapshot.active_runs >= snapshot.max_active_runs:
        return False, "Organization active-run limit reached."
    if snapshot.max_run_cost_micros is not None:
        if estimated_run_cost_micros is None:
            return False, "Cannot verify the run cost against the configured per-run cap."
        if estimated_run_cost_micros > snapshot.max_run_cost_micros:
            return False, "Estimated run cost exceeds the configured per-run cap."
    if snapshot.monthly_budget_micros is not None:
        if snapshot.unpriced_runs:
            return False, "Monthly budget enforcement is blocked by previously unpriced executions."
        if snapshot.spent_micros + snapshot.reserved_micros > snapshot.monthly_budget_micros:
            return False, "Organization monthly runtime budget is exhausted."
        if estimated_run_cost_micros is None:
            return False, "Cannot verify the run cost against the configured monthly budget."
        if (
            snapshot.spent_micros + snapshot.reserved_micros + estimated_run_cost_micros
            > snapshot.monthly_budget_micros
        ):
            return False, "Estimated run cost would exceed the monthly runtime budget."
    return True, None


def month_window(now: datetime | None = None) -> tuple[datetime, datetime]:
    current = (now or datetime.now(UTC)).astimezone(UTC)
    start = current.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    if start.month == 12:
        end = start.replace(year=start.year + 1, month=1)
    else:
        end = start.replace(month=start.month + 1)
    return start, end
