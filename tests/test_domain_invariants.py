import pytest
from orgos_domain.policy import Decision, RiskLevel, authorize
from orgos_domain.tasks import Task, TaskStatus, transition


def test_task_transition_happy_path() -> None:
    task = Task("t-1", "Draft plan")
    for status in (TaskStatus.READY, TaskStatus.RUNNING, TaskStatus.REVIEW, TaskStatus.DONE):
        task = transition(task, status)
    assert task.status is TaskStatus.DONE


def test_terminal_task_cannot_restart() -> None:
    with pytest.raises(ValueError, match="Invalid task transition"):
        transition(Task("t-2", "Done", TaskStatus.DONE), TaskStatus.READY)


@pytest.mark.parametrize("risk", [RiskLevel.HIGH, RiskLevel.CRITICAL])
def test_high_risk_requires_human_approval(risk: RiskLevel) -> None:
    assert authorize(risk) is Decision.REQUIRE_APPROVAL
    assert authorize(risk, human_approved=True) is Decision.ALLOW


def test_low_and_medium_risk_are_allowed() -> None:
    assert authorize(RiskLevel.LOW) is Decision.ALLOW
    assert authorize(RiskLevel.MEDIUM) is Decision.ALLOW
