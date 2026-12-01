from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ExecutionRunCreate(BaseModel):
    idempotency_key: str | None = Field(default=None, min_length=8, max_length=160)


class ExecutionApprovalRequest(BaseModel):
    approved: bool
    reason: str = Field(min_length=3, max_length=2000)


class ExecutionCancelRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=2000)


class RuntimePolicyUpdate(BaseModel):
    monthly_budget_micros: int | None = Field(default=None, ge=0)
    max_run_cost_micros: int | None = Field(default=None, ge=0)
    max_active_runs: int = Field(default=5, ge=1, le=100)
    paused: bool = False
    pause_reason: str | None = Field(default=None, max_length=2000)


class RuntimePolicyRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    organization_id: UUID
    monthly_budget_micros: int | None
    max_run_cost_micros: int | None
    max_active_runs: int
    paused: bool
    pause_reason: str | None
    updated_at: datetime


class UsageSummaryRead(BaseModel):
    organization_id: UUID
    currency: str
    period_start: datetime
    period_end: datetime
    total_cost_micros: int
    priced_cost_micros: int
    unpriced_runs: int
    input_tokens: int
    output_tokens: int
    active_runs: int
    completed_runs: int
    failed_runs: int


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
    input_tokens: int
    output_tokens: int
    total_cost_micros: int | None
    cost_status: str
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
