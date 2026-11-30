from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class OrganizationCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    slug: str = Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", max_length=80)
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
    slug: str = Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", max_length=80)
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
    code: str = Field(pattern=r"^[a-z0-9_.-]+$", max_length=80)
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


class AgentRead(ORMModel):
    id: UUID
    organization_id: UUID
    role_id: UUID
    display_name: str
    provider: str | None
    model: str | None
    status: str


class GoalCreate(BaseModel):
    title: str = Field(min_length=1, max_length=240)
    description: str = Field(min_length=1)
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


class TaskCreate(BaseModel):
    title: str = Field(min_length=1, max_length=240)
    description: str | None = None
    goal_id: UUID | None = None
    parent_task_id: UUID | None = None
    owner_role_id: UUID | None = None
    owner_agent_id: UUID | None = None
    acceptance_criteria: list[str] = Field(min_length=1)
    budget_limit: int | None = Field(default=None, ge=0)
    due_at: datetime | None = None


class TaskRead(ORMModel):
    id: UUID
    organization_id: UUID
    goal_id: UUID | None
    parent_task_id: UUID | None
    title: str
    description: str | None
    status: str
    owner_role_id: UUID | None
    owner_agent_id: UUID | None
    acceptance_criteria: list[str]
    budget_limit: int | None
    due_at: datetime | None


class TaskTransition(BaseModel):
    target_status: str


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
