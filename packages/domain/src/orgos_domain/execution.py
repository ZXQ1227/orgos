from enum import StrEnum


class RunStatus(StrEnum):
    AWAITING_APPROVAL = "awaiting_approval"
    QUEUED = "queued"
    RUNNING = "running"
    RETRY_WAIT = "retry_wait"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    REJECTED = "rejected"


def policy_for_risk(risk_level: str) -> tuple[bool, int, int]:
    if risk_level not in {"low", "medium", "high", "critical"}:
        raise ValueError(f"Unknown risk level: {risk_level}")
    return risk_level in {"high", "critical"}, 3, 180
