from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ExecutionRunCreate(BaseModel):
    idempotency_key: str | None = Field(default=None, min_length=8, max_length=160)


class ExecutionApprovalRequest(BaseModel):
    approved: bool
    reason: str = Field(default="操作员在工作台确认", min_length=1, max_length=2000)


class ExecutionCancelRequest(BaseModel):
    reason: str = Field(default="操作员取消执行", min_length=1, max_length=2000)


class RuntimePolicyUpdate(BaseModel):
    max_active_runs: int = Field(default=5, ge=1, le=100)
    paused: bool = False
    pause_reason: str | None = Field(default=None, max_length=2000)


class RuntimePolicyRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    organization_id: UUID
    max_active_runs: int
    paused: bool
    pause_reason: str | None
    updated_at: datetime


class ExecutionRunRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    organization_id: UUID
    task_id: UUID
    agent_id: UUID
    status: str
    risk_level: str
    action_hash: str
    attempt_count: int
    max_attempts: int
    idempotency_key: str
    approved_by: str | None
    approval_reason: str | None
    started_at: datetime | None
    completed_at: datetime | None
    error_code: str | None
    error_message: str | None
    cancel_requested_at: datetime | None
    delegation_revoked_at: datetime | None
    delegation_revoked_by: str | None
    created_at: datetime


class ExecutionEventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    event_type: str
    payload: dict
    occurred_at: datetime


class DeliverableRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    kind: str
    title: str
    content: str
    content_hash: str
    created_at: datetime
