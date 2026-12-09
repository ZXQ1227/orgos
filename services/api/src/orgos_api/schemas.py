from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class OrganizationCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    slug: str | None = Field(default=None, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", max_length=80)
    description: str | None = None


class OrganizationRead(ORMModel):
    id: UUID
    name: str
    slug: str
    description: str | None
    status: str
    created_at: datetime


class DepartmentCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    slug: str | None = Field(default=None, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", max_length=80)
    parent_id: UUID | None = None
    description: str | None = None


class DepartmentRead(ORMModel):
    id: UUID
    organization_id: UUID
    parent_id: UUID | None
    name: str
    slug: str
    description: str | None


class RoleCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    code: str | None = Field(default=None, pattern=r"^[a-z0-9_.-]+$", max_length=80)
    department_id: UUID | None = None
    description: str | None = None
    responsibility: str = Field(min_length=1)
    authority_scope: list[str] = Field(default_factory=list)
    risk_ceiling: Literal["low", "medium", "high", "critical"] = "low"


class RoleRead(ORMModel):
    id: UUID
    organization_id: UUID
    department_id: UUID | None
    name: str
    code: str
    description: str | None
    responsibility: str
    authority_scope: list[str]
    risk_ceiling: str


class AgentCreate(BaseModel):
    role_id: UUID
    display_name: str = Field(min_length=1, max_length=160)
    provider: str | None = None
    model: str | None = None
    config: dict = Field(default_factory=dict)
    max_concurrency: int = Field(default=1, ge=1, le=100)
    dispatch_enabled: bool = True


class AgentRead(ORMModel):
    id: UUID
    organization_id: UUID
    role_id: UUID
    display_name: str
    provider: str | None
    model: str | None
    status: str
    max_concurrency: int
    dispatch_enabled: bool


class SkillRequirement(BaseModel):
    code: str = Field(pattern=r"^[a-z0-9_.-]+$", max_length=100)
    min_proficiency: int = Field(default=3, ge=1, le=5)


class GoalCreate(BaseModel):
    title: str = Field(min_length=1, max_length=240)
    description: str = Field(default="", max_length=5000)
    success_metrics: list[dict] = Field(default_factory=list)
    due_at: datetime | None = None


class GoalRead(ORMModel):
    id: UUID
    organization_id: UUID
    title: str
    description: str
    success_metrics: list[dict]
    status: str
    due_at: datetime | None
    final_summary_markdown: str | None = None
    completed_at: datetime | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class TaskCreate(BaseModel):
    title: str = Field(min_length=1, max_length=240)
    description: str | None = None
    goal_id: UUID | None = None
    parent_task_id: UUID | None = None
    owner_role_id: UUID | None = None
    owner_agent_id: UUID | None = None
    acceptance_criteria: list[str] = Field(default_factory=list)
    due_at: datetime | None = None
    risk_level: Literal["low", "medium", "high", "critical"] = "low"
    required_capabilities: list[SkillRequirement] = Field(default_factory=list, max_length=20)
    requires_human_review: bool = False


class TaskRead(ORMModel):
    id: UUID
    organization_id: UUID
    goal_id: UUID | None
    parent_task_id: UUID | None
    title: str
    description: str | None
    status: str
    attention_reason: str | None = None
    auto_provisioned_agent: bool = False
    draft_skill_json: dict | None = None
    last_review_feedback: str | None = None
    requires_human_review: bool = False
    auto_qa_attempts: int = 0
    auto_qa_report_json: dict | None = None
    owner_role_id: UUID | None
    owner_agent_id: UUID | None
    acceptance_criteria: list[str]
    due_at: datetime | None
    risk_level: str
    required_capabilities: list[SkillRequirement]
    created_at: datetime | None = None
    updated_at: datetime | None = None


class TaskTransition(BaseModel):
    target_status: str
    expected_status: str | None = Field(
        default=None,
        pattern=r"^(running|needs_attention|review|done|cancelled)$",
    )


class TaskAcceptRequest(BaseModel):
    expected_status: str = Field(default="review", pattern=r"^review$")
    comment: str | None = Field(default=None, max_length=2000)
    accept_experience_ids: list[UUID] = Field(default_factory=list, max_length=20)
    verify_agent_capabilities: bool = True
    promote_to_skill_candidate: bool = True
    candidate_policy_version: str | None = Field(
        default=None, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,79}$"
    )


class TaskRejectRequest(BaseModel):
    expected_status: str = Field(default="review", pattern=r"^review$")
    feedback: str = Field(min_length=3, max_length=2000)


class AuditEventRead(ORMModel):
    id: UUID
    organization_id: UUID
    actor_type: str
    actor_id: str
    action: str
    aggregate_type: str
    aggregate_id: UUID
    payload: dict
    occurred_at: datetime
