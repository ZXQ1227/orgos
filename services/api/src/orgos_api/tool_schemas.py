from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ToolDefinitionRead(BaseModel):
    code: str
    name: str
    description: str
    version: str
    risk_level: str
    requires_approval: bool
    execution_mode: str
    side_effect_mode: str
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    replay_policy: str
    enabled: bool


class AgentToolGrantCreate(BaseModel):
    tool_code: str = Field(min_length=2, max_length=100)
    enabled: bool = True
    reason: str = Field(min_length=3, max_length=2000)


class AgentToolGrantRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    organization_id: UUID
    agent_id: UUID
    tool_code: str
    enabled: bool
    granted_by: str
    revision: int
    reason: str
    created_at: datetime


class ToolCallCreate(BaseModel):
    tool_code: str = Field(min_length=2, max_length=100)
    input: dict[str, Any]
    idempotency_key: str = Field(min_length=8, max_length=160)


class ToolCallApproval(BaseModel):
    approved: bool
    reason: str = Field(min_length=3, max_length=2000)


class ToolCallRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    organization_id: UUID
    run_id: UUID
    agent_id: UUID
    tool_code: str
    tool_version: str
    side_effect_mode: str
    status: str
    risk_level: str
    requires_approval: bool
    input_hash: str
    input_json: dict[str, Any]
    result_json: dict[str, Any] | None
    output_hash: str | None
    error_code: str | None
    error_message: str | None
    approved_by: str | None
    approved_at: datetime | None
    approval_expires_at: datetime | None
    approval_scope_hash: str | None
    approval_reason: str | None
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None


class ToolEnableUpdate(BaseModel):
    enabled: bool
    reason: str = Field(min_length=3, max_length=2000)



class ToolAuditEventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    actor_type: str
    actor_id: str
    action: str
    aggregate_type: str
    aggregate_id: UUID
    payload: dict[str, Any]
    occurred_at: datetime


class ToolRecoveryEvidenceCreate(BaseModel):
    evidence_type: str = Field(min_length=3, max_length=40)
    source: str = Field(min_length=2, max_length=120)
    reference: str | None = Field(default=None, max_length=500)
    observed_at: datetime | None = None
    summary: str = Field(min_length=3, max_length=2000)
    details: dict[str, Any] = Field(default_factory=dict)
    receipt_id: str | None = Field(default=None, min_length=1, max_length=200)
    outcome: str | None = Field(default=None, pattern="^(succeeded|not_executed|unknown)$")
    signature: str | None = Field(default=None, pattern="^sha256=[a-f0-9]{64}$")


class ToolRecoveryResolve(BaseModel):
    expected_version: int = Field(ge=1)
    outcome: str = Field(pattern="^(confirmed_succeeded|confirmed_not_executed|inconclusive)$")
    reason: str = Field(min_length=3, max_length=2000)
    verified_result: dict[str, Any] | None = None


class ToolRecoveryEventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    organization_id: UUID
    case_id: UUID
    event_type: str
    actor_id: str
    payload: dict[str, Any]
    occurred_at: datetime
    previous_event_hash: str | None
    event_hash: str


class ToolRecoveryCaseRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    organization_id: UUID
    tool_call_id: UUID
    status: str
    episode: int
    opened_reason: str
    opened_at: datetime
    resolved_outcome: str | None
    resolution_action: str | None
    resolution_reason: str | None
    resolved_by: str | None
    resolved_at: datetime | None
    version: int
    chain_valid: bool = True
    events: list[ToolRecoveryEventRead] = Field(default_factory=list)
