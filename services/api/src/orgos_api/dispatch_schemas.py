from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class CapabilityRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    agent_id: UUID
    code: str
    proficiency: int
    verified: bool
    status: str
    evidence: str | None


class CapabilityCreate(BaseModel):
    code: str = Field(pattern=r"^[a-z0-9_.-]+$", max_length=100)
    proficiency: int = Field(ge=1, le=5)
    evidence: str | None = Field(default=None, max_length=2000)


class CapabilityUpdate(BaseModel):
    proficiency: int = Field(ge=1, le=5)
    status: str = Field(pattern=r"^(active|inactive)$")
    evidence: str | None = Field(default=None, max_length=2000)


class DispatchRecommendRequest(BaseModel):
    task_id: UUID


class DispatchProposalRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    task_id: UUID
    status: str
    strategy_version: str
    candidate_snapshot: list[dict]
    selected_agent_id: UUID | None
    decision_reason: str | None
    created_at: datetime


class DispatchDecisionRequest(BaseModel):
    agent_id: UUID
    reason: str | None = Field(default=None, max_length=2000)


class CapabilityVerifyRequest(BaseModel):
    verified: bool
    reason: str = Field(min_length=3, max_length=2000)
