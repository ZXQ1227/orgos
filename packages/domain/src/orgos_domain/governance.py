from dataclasses import dataclass


@dataclass(frozen=True)
class RuntimeControlSnapshot:
    max_active_runs: int
    active_runs: int
    paused: bool


def can_start_run(snapshot: RuntimeControlSnapshot) -> tuple[bool, str | None]:
    if snapshot.paused:
        return False, "Organization runtime is paused."
    if snapshot.active_runs >= snapshot.max_active_runs:
        return False, "Organization active-run limit reached."
    return True, None
