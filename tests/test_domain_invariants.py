from datetime import UTC, datetime, timedelta

import pytest
from orgos_domain.execution import RunStatus
from orgos_domain.policy import ApprovalGrant, Decision, RiskLevel, authorize
from orgos_domain.tasks import ALLOWED_TRANSITIONS, Task, TaskStatus, transition


def test_task_transition_happy_path() -> None:
    task = Task("t-1", "Draft plan")
    assert task.status is TaskStatus.RUNNING
    for status in (
        TaskStatus.NEEDS_ATTENTION,
        TaskStatus.RUNNING,
        TaskStatus.REVIEW,
        TaskStatus.DONE,
    ):
        task = transition(task, status)
    assert task.status is TaskStatus.DONE


def test_terminal_task_cannot_restart() -> None:
    with pytest.raises(ValueError, match="Invalid task transition"):
        transition(Task("t-2", "Done", TaskStatus.DONE), TaskStatus.RUNNING)


def test_high_risk_requires_scoped_approval() -> None:
    decision = authorize(RiskLevel.HIGH, action_hash="sha256:abc", scope="repo:write")
    assert decision is Decision.REQUIRE_APPROVAL


def test_approval_is_bound_to_exact_action_and_scope() -> None:
    grant = ApprovalGrant(
        approval_id="approval-1",
        approved_by="operator-1",
        action_hash="sha256:abc",
        scope="repo:write",
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    assert (
        authorize(RiskLevel.CRITICAL, action_hash="sha256:abc", scope="repo:write", approval=grant)
        is Decision.ALLOW
    )
    assert (
        authorize(
            RiskLevel.CRITICAL, action_hash="sha256:changed", scope="repo:write", approval=grant
        )
        is Decision.DENY
    )
    assert (
        authorize(RiskLevel.CRITICAL, action_hash="sha256:abc", scope="repo:admin", approval=grant)
        is Decision.DENY
    )


@pytest.mark.parametrize(
    "grant_changes",
    [
        {"revoked_at": datetime.now(UTC)},
        {"consumed_at": datetime.now(UTC)},
        {"expires_at": datetime.now(UTC) - timedelta(seconds=1)},
    ],
)
def test_revoked_consumed_or_expired_approval_is_denied(
    grant_changes: dict[str, datetime],
) -> None:
    values = {
        "approval_id": "approval-2",
        "approved_by": "operator-1",
        "action_hash": "sha256:abc",
        "scope": "repo:write",
        "expires_at": datetime.now(UTC) + timedelta(minutes=5),
    }
    values.update(grant_changes)
    grant = ApprovalGrant(**values)
    assert (
        authorize(RiskLevel.HIGH, action_hash="sha256:abc", scope="repo:write", approval=grant)
        is Decision.DENY
    )


def test_low_and_medium_risk_do_not_require_approval() -> None:
    assert authorize(RiskLevel.LOW, action_hash="x", scope="internal") is Decision.ALLOW
    assert authorize(RiskLevel.MEDIUM, action_hash="x", scope="internal") is Decision.ALLOW



def test_agent_run_has_explicit_tool_wait_states() -> None:
    assert RunStatus.AWAITING_TOOL_APPROVAL.value == "awaiting_tool_approval"
    assert RunStatus.AWAITING_TOOL_RESULT.value == "awaiting_tool_result"


def test_every_task_status_transition_matches_the_canonical_graph() -> None:
    for current in TaskStatus:
        for target in TaskStatus:
            task = Task("matrix-task", "Transition matrix", current)
            if target in ALLOWED_TRANSITIONS[current]:
                assert transition(task, target).status is target
            else:
                with pytest.raises(ValueError, match="Invalid task transition"):
                    transition(task, target)
