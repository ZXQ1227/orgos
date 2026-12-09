from dataclasses import dataclass
from enum import StrEnum


class TaskStatus(StrEnum):
    RUNNING = "running"
    NEEDS_ATTENTION = "needs_attention"
    REVIEW = "review"
    DONE = "done"
    CANCELLED = "cancelled"


ALLOWED_TRANSITIONS: dict[TaskStatus, set[TaskStatus]] = {
    TaskStatus.RUNNING: {
        TaskStatus.REVIEW,
        TaskStatus.NEEDS_ATTENTION,
        TaskStatus.CANCELLED,
    },
    TaskStatus.NEEDS_ATTENTION: {
        TaskStatus.RUNNING,
        TaskStatus.CANCELLED,
    },
    TaskStatus.REVIEW: {
        TaskStatus.DONE,
        TaskStatus.RUNNING,
        TaskStatus.CANCELLED,
    },
    TaskStatus.DONE: set(),
    TaskStatus.CANCELLED: set(),
}


@dataclass(frozen=True)
class Task:
    id: str
    title: str
    status: TaskStatus = TaskStatus.RUNNING


def transition(task: Task, target: TaskStatus) -> Task:
    if target not in ALLOWED_TRANSITIONS[task.status]:
        raise ValueError(f"Invalid task transition: {task.status} -> {target}")
    return Task(id=task.id, title=task.title, status=target)
