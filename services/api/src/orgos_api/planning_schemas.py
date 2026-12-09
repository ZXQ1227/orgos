from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from orgos_api.schemas import GoalRead, SkillRequirement, TaskRead


class PlanTaskDraft(BaseModel):
    title: str = Field(min_length=3, max_length=240)
    description: str = Field(min_length=1, max_length=4000)
    owner_role_code: str | None = Field(default=None, max_length=80)
    risk_level: Literal["low", "medium", "high", "critical"] = "low"
    required_capabilities: list[SkillRequirement] = Field(default_factory=list, max_length=20)
    acceptance_criteria: list[str] = Field(min_length=1, max_length=12)
    depends_on: list[int] = Field(default_factory=list, max_length=20)


class PlanDraft(BaseModel):
    title: str = Field(min_length=3, max_length=240)
    goal_interpretation: str = Field(min_length=1, max_length=5000)
    summary: str = Field(min_length=1, max_length=5000)
    assumptions: list[str] = Field(default_factory=list, max_length=20)
    risks: list[str] = Field(default_factory=list, max_length=20)
    tasks: list[PlanTaskDraft] = Field(min_length=1, max_length=30)

    @model_validator(mode="after")
    def validate_dependencies(self) -> "PlanDraft":
        count = len(self.tasks)
        for index, task in enumerate(self.tasks):
            if index in task.depends_on:
                raise ValueError("A task cannot depend on itself")
            if any(dep < 0 or dep >= count for dep in task.depends_on):
                raise ValueError("Task dependency index is out of range")
            if len(set(task.depends_on)) != len(task.depends_on):
                raise ValueError("Duplicate task dependency")
        graph = {i: task.depends_on for i, task in enumerate(self.tasks)}
        visiting: set[int] = set()
        visited: set[int] = set()

        def visit(node: int) -> None:
            if node in visiting:
                raise ValueError("Task dependencies contain a cycle")
            if node in visited:
                return
            visiting.add(node)
            for dependency in graph[node]:
                visit(dependency)
            visiting.remove(node)
            visited.add(node)

        for node in graph:
            visit(node)
        return self


class PlanGenerateRequest(BaseModel):
    planning_context: str | None = Field(default=None, max_length=5000)


class PlanReviseRequest(BaseModel):
    title: str = Field(min_length=3, max_length=240)
    goal_interpretation: str = Field(min_length=1, max_length=5000)
    summary: str = Field(min_length=1, max_length=5000)
    assumptions: list[str] = Field(default_factory=list, max_length=20)
    risks: list[str] = Field(default_factory=list, max_length=20)
    tasks: list[PlanTaskDraft] = Field(min_length=1, max_length=30)


class PlanDecisionRequest(BaseModel):
    decision: Literal["approve", "reject"]
    expected_content_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    comment: str | None = Field(default=None, max_length=2000)


class PlanProposalRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    goal_id: UUID
    status: str
    provider: str
    model: str
    title: str
    goal_interpretation: str
    summary: str
    assumptions: list[str]
    risks: list[str]
    tasks: list[dict]
    content_hash: str
    applied_task_ids: list[UUID]


class PlanApplyRead(BaseModel):
    plan_id: UUID
    status: str
    task_ids: list[UUID]


class GoalLaunchRequest(BaseModel):
    title: str = Field(min_length=1, max_length=240)
    description: str | None = Field(default=None, max_length=5000)
    success_metrics: list[dict] = Field(default_factory=list)
    due_at: datetime | None = None
    planning_context: str | None = Field(default=None, max_length=5000)


class GoalLaunchRead(BaseModel):
    goal: GoalRead
    proposal: PlanProposalRead | None = None
    planner_error: str | None = None


class PlanApproveApplyRequest(BaseModel):
    expected_content_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    comment: str | None = Field(default=None, max_length=2000)


class PlanApproveApplyRead(BaseModel):
    proposal: PlanProposalRead
    goal: GoalRead
    tasks: list[TaskRead]


class PlanRegenerateRequest(BaseModel):
    feedback: str = Field(min_length=1, max_length=3000)


class GoalFeedbackRequest(BaseModel):
    feedback: str = Field(min_length=2, max_length=3000)


class GoalFeedbackRead(BaseModel):
    goal: GoalRead
    revision_task: TaskRead
