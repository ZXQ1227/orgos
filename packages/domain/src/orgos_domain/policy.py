from enum import StrEnum


class RiskLevel(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class Decision(StrEnum):
    ALLOW = "allow"
    REQUIRE_APPROVAL = "require_approval"
    DENY = "deny"


def authorize(risk: RiskLevel, *, human_approved: bool = False) -> Decision:
    if risk in {RiskLevel.HIGH, RiskLevel.CRITICAL}:
        return Decision.ALLOW if human_approved else Decision.REQUIRE_APPROVAL
    return Decision.ALLOW
