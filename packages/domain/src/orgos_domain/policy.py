from dataclasses import dataclass
from datetime import UTC, datetime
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


@dataclass(frozen=True)
class ApprovalGrant:
    approval_id: str
    approved_by: str
    action_hash: str
    scope: str
    expires_at: datetime
    revoked_at: datetime | None = None
    consumed_at: datetime | None = None


def authorize(
    risk: RiskLevel,
    *,
    action_hash: str,
    scope: str,
    approval: ApprovalGrant | None = None,
    now: datetime | None = None,
) -> Decision:
    if risk in {RiskLevel.LOW, RiskLevel.MEDIUM}:
        return Decision.ALLOW

    if approval is None:
        return Decision.REQUIRE_APPROVAL

    current_time = now or datetime.now(UTC)
    if (
        not approval.approval_id
        or not approval.approved_by
        or not approval.action_hash
        or not approval.scope
        or approval.action_hash != action_hash
        or approval.scope != scope
        or approval.expires_at.tzinfo is None
        or approval.expires_at <= current_time
        or approval.revoked_at is not None
        or approval.consumed_at is not None
    ):
        return Decision.DENY

    return Decision.ALLOW
