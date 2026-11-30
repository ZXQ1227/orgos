import pytest
from pydantic import ValidationError

from orgos_api.planning_schemas import PlanDraft


def task(title: str, depends_on: list[int]) -> dict:
    return {
        "title": title,
        "description": "A test task",
        "owner_role_code": None,
        "acceptance_criteria": ["A verifiable outcome"],
        "depends_on": depends_on,
    }


def base(tasks: list[dict]) -> dict:
    return {
        "title": "Test plan",
        "goal_interpretation": "Test interpretation",
        "summary": "Test summary",
        "assumptions": [],
        "risks": [],
        "tasks": tasks,
    }


def test_valid_dependency_graph_is_accepted() -> None:
    draft = PlanDraft.model_validate(
        base([task("First", []), task("Second", [0]), task("Third", [0, 1])])
    )
    assert len(draft.tasks) == 3


@pytest.mark.parametrize(
    "tasks",
    [
        [task("Self", [0])],
        [task("First", [1]), task("Second", [0])],
        [task("Out of range", [2])],
        [task("Duplicate edge", [0, 0])],
    ],
)
def test_invalid_dependency_graph_is_rejected(tasks: list[dict]) -> None:
    with pytest.raises(ValidationError):
        PlanDraft.model_validate(base(tasks))
