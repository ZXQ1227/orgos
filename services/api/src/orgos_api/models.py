from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class Organization(TimestampMixin, Base):
    __tablename__ = "organizations"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    slug: Mapped[str] = mapped_column(String(80), unique=True, nullable=False, index=True)
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(24), default="active", nullable=False)


class Department(TimestampMixin, Base):
    __tablename__ = "departments"
    __table_args__ = (UniqueConstraint("organization_id", "slug"),)

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    parent_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("departments.id", ondelete="SET NULL")
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    slug: Mapped[str] = mapped_column(String(80), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)


class Role(TimestampMixin, Base):
    __tablename__ = "roles"
    __table_args__ = (UniqueConstraint("organization_id", "code"),)

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    department_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("departments.id", ondelete="SET NULL")
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    code: Mapped[str] = mapped_column(String(80), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    responsibility: Mapped[str] = mapped_column(Text, nullable=False)
    authority_scope: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    risk_ceiling: Mapped[str] = mapped_column(String(24), default="low", nullable=False)


class AgentInstance(TimestampMixin, Base):
    __tablename__ = "agent_instances"
    __table_args__ = (
        UniqueConstraint("id", "organization_id", name="uq_agent_instances_id_organization"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    role_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("roles.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    display_name: Mapped[str] = mapped_column(String(160), nullable=False)
    provider: Mapped[str | None] = mapped_column(String(80))
    model: Mapped[str | None] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(24), default="configured", nullable=False)
    config: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    max_concurrency: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    dispatch_enabled: Mapped[bool] = mapped_column(default=True, nullable=False)


class Goal(TimestampMixin, Base):
    __tablename__ = "goals"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    success_metrics: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="draft", nullable=False)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Task(TimestampMixin, Base):
    __tablename__ = "tasks"
    __table_args__ = (
        Index("ix_tasks_org_status", "organization_id", "status"),
        Index("ix_tasks_goal", "goal_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    goal_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("goals.id", ondelete="SET NULL")
    )
    parent_task_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("tasks.id", ondelete="SET NULL")
    )
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(24), default="backlog", nullable=False)
    owner_role_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("roles.id", ondelete="RESTRICT")
    )
    owner_agent_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("agent_instances.id", ondelete="RESTRICT")
    )
    acceptance_criteria: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    budget_limit: Mapped[int | None] = mapped_column(Integer)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    risk_level: Mapped[str] = mapped_column(String(24), default="low", nullable=False)
    required_capabilities: Mapped[list] = mapped_column(JSON, default=list, nullable=False)


class TaskDependency(Base):
    __tablename__ = "task_dependencies"
    __table_args__ = (UniqueConstraint("task_id", "depends_on_task_id"),)

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    task_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False
    )
    depends_on_task_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False
    )


class PlanProposal(TimestampMixin, Base):
    __tablename__ = "plan_proposals"
    __table_args__ = (Index("ix_plan_proposals_org_status", "organization_id", "status"),)

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    goal_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("goals.id", ondelete="CASCADE"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(String(32), default="pending_approval", nullable=False)
    provider: Mapped[str] = mapped_column(String(80), nullable=False)
    model: Mapped[str] = mapped_column(String(120), nullable=False)
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    goal_interpretation: Mapped[str] = mapped_column(Text, nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    assumptions: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    risks: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    tasks: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    applied_task_ids: Mapped[list] = mapped_column(JSON, default=list, nullable=False)


class Approval(Base):
    __tablename__ = "approvals"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    proposal_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("plan_proposals.id", ondelete="CASCADE"), nullable=False, index=True
    )
    decision: Mapped[str] = mapped_column(String(16), nullable=False)
    action_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    actor_id: Mapped[str] = mapped_column(String(160), nullable=False)
    comment: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class AuditEvent(Base):
    __tablename__ = "audit_events"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    actor_type: Mapped[str] = mapped_column(String(24), nullable=False)
    actor_id: Mapped[str] = mapped_column(String(160), nullable=False)
    action: Mapped[str] = mapped_column(String(120), nullable=False)
    aggregate_type: Mapped[str] = mapped_column(String(80), nullable=False)
    aggregate_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )



class AgentCapability(TimestampMixin, Base):
    __tablename__ = "agent_capabilities"
    __table_args__ = (UniqueConstraint("agent_id", "code"),)

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    agent_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("agent_instances.id", ondelete="CASCADE"), nullable=False, index=True
    )
    code: Mapped[str] = mapped_column(String(100), nullable=False)
    proficiency: Mapped[int] = mapped_column(Integer, nullable=False)
    verified: Mapped[bool] = mapped_column(default=False, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="active", nullable=False)
    evidence: Mapped[str | None] = mapped_column(Text)


class AssignmentProposal(TimestampMixin, Base):
    __tablename__ = "assignment_proposals"
    __table_args__ = (Index("ix_assignment_proposals_task_status", "task_id", "status"),)

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    task_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(String(24), default="pending", nullable=False)
    strategy_version: Mapped[str] = mapped_column(String(40), nullable=False)
    candidate_snapshot: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    selected_agent_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("agent_instances.id", ondelete="RESTRICT")
    )
    decision_reason: Mapped[str | None] = mapped_column(Text)
    decided_by: Mapped[str | None] = mapped_column(String(160))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AgentRun(TimestampMixin, Base):
    __tablename__ = "agent_runs"
    __table_args__ = (
        UniqueConstraint("organization_id", "idempotency_key"),
        Index("ix_agent_runs_queue", "status", "next_attempt_at", "created_at"),
        Index("ix_agent_runs_agent_status", "agent_id", "status"),
        Index("ix_agent_runs_task_status", "task_id", "status"),
    )
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    task_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False, index=True
    )
    agent_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("agent_instances.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(String(32), default="queued", nullable=False)
    risk_level: Mapped[str] = mapped_column(String(24), nullable=False)
    action_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(160), nullable=False)
    delegation_payload: Mapped[dict | None] = mapped_column(JSON)
    delegation_signature: Mapped[str | None] = mapped_column(String(64))
    delegation_revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delegation_revoked_by: Mapped[str | None] = mapped_column(String(160))
    delegation_revocation_reason: Mapped[str | None] = mapped_column(Text)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_cost_micros: Mapped[int | None] = mapped_column(BigInteger)
    cost_status: Mapped[str] = mapped_column(String(24), default="unpriced", nullable=False)
    cancel_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancel_requested_by: Mapped[str | None] = mapped_column(String(160))
    cancel_reason: Mapped[str | None] = mapped_column(Text)
    lease_owner: Mapped[str | None] = mapped_column(String(200))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_code: Mapped[str | None] = mapped_column(String(100))
    error_message: Mapped[str | None] = mapped_column(Text)
    approved_by: Mapped[str | None] = mapped_column(String(160))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approval_reason: Mapped[str | None] = mapped_column(Text)


class AgentRunEvent(Base):
    __tablename__ = "agent_run_events"
    __table_args__ = (Index("ix_agent_run_events_run_time", "run_id", "occurred_at"),)
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    run_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("agent_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    event_type: Mapped[str] = mapped_column(String(100), nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class AgentRunDeliverable(Base):
    __tablename__ = "agent_run_deliverables"
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    run_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("agent_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(40), nullable=False)
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )



class OrganizationRuntimePolicy(TimestampMixin, Base):
    __tablename__ = "organization_runtime_policies"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    monthly_budget_micros: Mapped[int | None] = mapped_column(BigInteger)
    max_run_cost_micros: Mapped[int | None] = mapped_column(BigInteger)
    max_active_runs: Mapped[int] = mapped_column(Integer, default=5, nullable=False)
    paused: Mapped[bool] = mapped_column(default=False, nullable=False)
    pause_reason: Mapped[str | None] = mapped_column(Text)


class AgentUsageRecord(Base):
    __tablename__ = "agent_usage_records"
    __table_args__ = (
        UniqueConstraint("run_id", "attempt_number"),
        Index("ix_agent_usage_org_recorded", "organization_id", "recorded_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    run_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("agent_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    agent_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("agent_instances.id", ondelete="RESTRICT"), nullable=False
    )
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False)
    provider: Mapped[str] = mapped_column(String(80), nullable=False)
    model: Mapped[str | None] = mapped_column(String(120))
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    cost_micros: Mapped[int | None] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(String(3), default="USD", nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class ToolDefinition(Base):
    __tablename__ = "tool_definitions"

    code: Mapped[str] = mapped_column(String(100), primary_key=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[str] = mapped_column(String(40), nullable=False)
    risk_level: Mapped[str] = mapped_column(String(24), nullable=False)
    requires_approval: Mapped[bool] = mapped_column(default=False, nullable=False)
    execution_mode: Mapped[str] = mapped_column(String(40), nullable=False)
    side_effect_mode: Mapped[str] = mapped_column(String(24), default="non_idempotent", nullable=False)
    input_schema: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    output_schema: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    replay_policy: Mapped[str] = mapped_column(String(32), default="manual_only", nullable=False)
    timeout_seconds: Mapped[int] = mapped_column(Integer, default=5, nullable=False)
    enabled: Mapped[bool] = mapped_column(default=True, nullable=False)


class AgentToolGrant(Base):
    __tablename__ = "agent_tool_grants"
    __table_args__ = (UniqueConstraint("organization_id", "agent_id", "tool_code"),)

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    agent_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("agent_instances.id", ondelete="CASCADE"), nullable=False, index=True
    )
    tool_code: Mapped[str] = mapped_column(
        String(100), ForeignKey("tool_definitions.code", ondelete="RESTRICT"), nullable=False
    )
    enabled: Mapped[bool] = mapped_column(default=True, nullable=False)
    granted_by: Mapped[str] = mapped_column(String(160), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class AgentToolCall(Base):
    __tablename__ = "agent_tool_calls"
    __table_args__ = (
        UniqueConstraint("organization_id", "idempotency_key"),
        Index("ix_agent_tool_calls_queue", "status", "created_at"),
        Index("ix_agent_tool_calls_run", "run_id", "created_at"),
        Index("ix_agent_tool_calls_lease", "status", "lease_expires_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    run_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("agent_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    agent_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("agent_instances.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    tool_code: Mapped[str] = mapped_column(
        String(100), ForeignKey("tool_definitions.code", ondelete="RESTRICT"), nullable=False
    )
    tool_version: Mapped[str] = mapped_column(String(40), nullable=False)
    side_effect_mode: Mapped[str] = mapped_column(String(24), default="non_idempotent", nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(160), nullable=False)
    input_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    input_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    output_schema_snapshot: Mapped[dict | None] = mapped_column(JSON)
    replay_policy_snapshot: Mapped[str] = mapped_column(String(32), default="manual_only", nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    risk_level: Mapped[str] = mapped_column(String(24), nullable=False)
    requires_approval: Mapped[bool] = mapped_column(default=False, nullable=False)
    result_json: Mapped[dict | None] = mapped_column(JSON)
    output_hash: Mapped[str | None] = mapped_column(String(64))
    error_code: Mapped[str | None] = mapped_column(String(100))
    error_message: Mapped[str | None] = mapped_column(Text)
    approved_by: Mapped[str | None] = mapped_column(String(160))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approval_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approval_scope_hash: Mapped[str | None] = mapped_column(String(64))
    approval_reason: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_owner: Mapped[str | None] = mapped_column(String(200))
    lease_generation: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    lease_heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class ToolRecoveryCase(TimestampMixin, Base):
    __tablename__ = "tool_recovery_cases"
    __table_args__ = (
        UniqueConstraint("tool_call_id"),
        Index("ix_tool_recovery_cases_org_status", "organization_id", "status"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    tool_call_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("agent_tool_calls.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(24), default="open", nullable=False)
    episode: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    opened_reason: Mapped[str] = mapped_column(String(100), nullable=False)
    opened_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    resolved_outcome: Mapped[str | None] = mapped_column(String(32))
    resolution_action: Mapped[str | None] = mapped_column(String(32))
    resolution_reason: Mapped[str | None] = mapped_column(Text)
    resolved_by: Mapped[str | None] = mapped_column(String(160))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class ToolRecoveryEvent(Base):
    __tablename__ = "tool_recovery_events"
    __table_args__ = (
        Index("ix_tool_recovery_events_case_time", "case_id", "occurred_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    case_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("tool_recovery_cases.id", ondelete="CASCADE"), nullable=False
    )
    event_type: Mapped[str] = mapped_column(String(40), nullable=False)
    actor_id: Mapped[str] = mapped_column(String(160), nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    previous_event_hash: Mapped[str | None] = mapped_column(String(64))
    event_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class IdentityRevocation(Base):
    """Durable revocation marker. Raw bearer tokens are never persisted."""

    __tablename__ = "identity_revocations"
    __table_args__ = (
        CheckConstraint(
            "revocation_type IN ('subject', 'session', 'token', 'service_principal')",
            name="ck_identity_revocations_type",
        ),
        UniqueConstraint("request_key", name="uq_identity_revocations_request_key"),
        Index(
            "ix_identity_revocations_lookup",
            "revocation_type",
            "issuer",
            "subject_id",
            "identifier_hash",
        ),
        Index("ix_identity_revocations_org", "organization_id", "revoked_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    revocation_type: Mapped[str] = mapped_column(String(32), nullable=False)
    issuer: Mapped[str] = mapped_column(String(160), default="orgos", nullable=False)
    subject_id: Mapped[str] = mapped_column(String(200), nullable=False)
    identifier_hash: Mapped[str | None] = mapped_column(String(64))
    organization_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE")
    )
    request_key: Mapped[str] = mapped_column(String(160), nullable=False)
    revoked_by_type: Mapped[str] = mapped_column(String(24), nullable=False)
    revoked_by: Mapped[str] = mapped_column(String(200), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    revoked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class IdentitySubjectLock(Base):
    """Stable lock row used to serialize authorization with subject revocation."""

    __tablename__ = "identity_subject_locks"

    issuer: Mapped[str] = mapped_column(String(160), primary_key=True)
    subject_id: Mapped[str] = mapped_column(String(200), primary_key=True)
    generation: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class SandboxInvocation(Base):
    __tablename__ = "sandbox_invocations"
    __table_args__ = (
        UniqueConstraint("invocation_id"),
        UniqueConstraint("nonce_hash"),
        Index("ix_sandbox_invocations_org_created", "organization_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    invocation_id: Mapped[str] = mapped_column(String(36), nullable=False)
    nonce_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    agent_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("agent_instances.id", ondelete="RESTRICT"), nullable=False
    )
    run_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("agent_runs.id", ondelete="CASCADE"), nullable=False
    )
    tool_call_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("agent_tool_calls.id", ondelete="CASCADE"), nullable=False
    )
    tool_code: Mapped[str] = mapped_column(String(100), nullable=False)
    tool_version: Mapped[str] = mapped_column(String(40), nullable=False)
    input_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    revocation_generation: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(
        String(24), default="issued", server_default="issued", nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    output_hash: Mapped[str | None] = mapped_column(String(64))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )



class ExperienceOwnerBinding(TimestampMixin, Base):
    """Explicit mapping from a verified human principal to that user's private Agent."""

    __tablename__ = "experience_owner_bindings"
    __table_args__ = (
        UniqueConstraint("organization_id", "owner_issuer", "owner_subject_id"),
        Index("ix_experience_owner_bindings_agent_status", "organization_id", "user_agent_id", "status"),
        Index(
            "uq_experience_owner_bindings_active_user_agent",
            "organization_id",
            "user_agent_id",
            unique=True,
            postgresql_where=text("status = 'active'"),
        ),
        ForeignKeyConstraint(
            ["user_agent_id", "organization_id"],
            ["agent_instances.id", "agent_instances.organization_id"],
            ondelete="RESTRICT",
        ),
        CheckConstraint("status IN ('pending', 'active', 'revoked')"),
        CheckConstraint("version > 0"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    owner_issuer: Mapped[str] = mapped_column(String(120), nullable=False)
    owner_subject_id: Mapped[str] = mapped_column(String(200), nullable=False)
    user_agent_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="pending", nullable=False)
    adopt_legacy_experiences: Mapped[bool] = mapped_column(default=False, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_by: Mapped[str] = mapped_column(String(200), nullable=False)


class MemoryRecord(TimestampMixin, Base):
    """Governed memory item. Content is a bounded summary, never source payload."""

    __tablename__ = "memory_records"
    __table_args__ = (
        CheckConstraint(
            "scope IN ('agent_private', 'user_private', 'org_shared', 'task_session')"
        ),
        CheckConstraint(
            "status IN ('active', 'revoked', 'archived', 'expired', 'deleted')",
            name="ck_memory_records_status",
        ),
        CheckConstraint("version > 0"),
        CheckConstraint("length(content_hash) = 64"),
        CheckConstraint(
            "(status = 'deleted' AND deleted_at IS NOT NULL AND "
            "deleted_by_type IS NOT NULL AND deleted_by_id IS NOT NULL "
            "AND deletion_reason IS NOT NULL) OR "
            "(status <> 'deleted' AND deleted_at IS NULL AND "
            "deleted_by_type IS NULL AND deleted_by_id IS NULL AND deletion_reason IS NULL)",
            name="ck_memory_records_deleted_metadata",
        ),
        CheckConstraint(
            "(scope = 'agent_private' AND owner_agent_id IS NOT NULL AND task_id IS NULL) OR "
            "(scope = 'user_private' AND owner_agent_id IS NOT NULL AND task_id IS NULL "
            "AND owner_issuer IS NOT NULL AND owner_subject_id IS NOT NULL) OR "
            "(scope = 'org_shared' AND owner_agent_id IS NOT NULL AND task_id IS NULL) OR "
            "(scope = 'task_session' AND owner_agent_id IS NOT NULL "
            "AND task_id IS NOT NULL AND expires_at IS NOT NULL)"
        ),
        ForeignKeyConstraint(
            ["owner_agent_id", "organization_id"],
            ["agent_instances.id", "agent_instances.organization_id"],
            ondelete="RESTRICT",
        ),
        UniqueConstraint("id", "organization_id", name="uq_memory_records_id_org"),
        Index("ix_memory_records_scope_status", "organization_id", "scope", "status"),
        Index("ix_memory_records_owner_agent", "organization_id", "owner_agent_id", "status"),
        Index("ix_memory_records_expiry", "status", "expires_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    scope: Mapped[str] = mapped_column(String(24), nullable=False)
    owner_agent_id: Mapped[UUID | None] = mapped_column(Uuid)
    owner_issuer: Mapped[str | None] = mapped_column(String(120))
    owner_subject_id: Mapped[str | None] = mapped_column(String(200))
    task_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("tasks.id", ondelete="CASCADE")
    )
    memory_type: Mapped[str] = mapped_column(String(40), nullable=False)
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    content_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="active", nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_by_type: Mapped[str | None] = mapped_column(String(24))
    deleted_by_id: Mapped[str | None] = mapped_column(String(200))
    deletion_reason: Mapped[str | None] = mapped_column(Text)
    created_by_type: Mapped[str] = mapped_column(String(24), nullable=False)
    created_by_id: Mapped[str] = mapped_column(String(200), nullable=False)


class MemoryEvidenceRef(Base):
    """Reference-only provenance for a MemoryRecord."""

    __tablename__ = "memory_evidence_refs"
    __table_args__ = (
        ForeignKeyConstraint(
            ["memory_id", "organization_id"],
            ["memory_records.id", "memory_records.organization_id"],
            ondelete="CASCADE",
        ),
        CheckConstraint("length(source_hash) = 64"),
        UniqueConstraint("memory_id", "source_type", "source_id"),
        Index("ix_memory_evidence_org_source", "organization_id", "source_type", "source_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    memory_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    source_type: Mapped[str] = mapped_column(String(40), nullable=False)
    source_id: Mapped[str] = mapped_column(String(200), nullable=False)
    source_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class MemoryAccessGrant(Base):
    """Explicit read grant. Memory grants never confer Tool or execution permissions."""

    __tablename__ = "memory_access_grants"
    __table_args__ = (
        ForeignKeyConstraint(
            ["memory_id", "organization_id"],
            ["memory_records.id", "memory_records.organization_id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["grantee_agent_id", "organization_id"],
            ["agent_instances.id", "agent_instances.organization_id"],
            ondelete="CASCADE",
        ),
        CheckConstraint(
            "(grantee_agent_id IS NOT NULL AND grantee_issuer IS NULL AND grantee_subject_id IS NULL) OR "
            "(grantee_agent_id IS NULL AND grantee_issuer IS NOT NULL AND grantee_subject_id IS NOT NULL)"
        ),
        Index("ix_memory_grants_target", "organization_id", "grantee_agent_id", "revoked_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    memory_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    grantee_agent_id: Mapped[UUID | None] = mapped_column(Uuid)
    grantee_issuer: Mapped[str | None] = mapped_column(String(120))
    grantee_subject_id: Mapped[str | None] = mapped_column(String(200))
    granted_by_issuer: Mapped[str] = mapped_column(String(120), nullable=False)
    granted_by_subject_id: Mapped[str] = mapped_column(String(200), nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class ExperienceExtractionJob(TimestampMixin, Base):
    __tablename__ = "experience_extraction_jobs"
    __table_args__ = (
        UniqueConstraint("organization_id", "idempotency_key"),
        UniqueConstraint("organization_id", "source_run_id", "extractor_version"),
        CheckConstraint("status IN ('queued', 'running', 'completed', 'failed', 'cancelled')"),
        CheckConstraint("attempt_count >= 0 AND max_attempts > 0"),
        CheckConstraint(
            "owner_model IN ('legacy_human', 'user_agent')",
            name="ck_experience_extraction_jobs_owner_model",
        ),
        CheckConstraint(
            "(owner_model = 'legacy_human' AND owner_agent_id IS NULL) OR "
            "(owner_model = 'user_agent' AND owner_agent_id IS NOT NULL)",
            name="ck_experience_extraction_jobs_owner_model_agent",
        ),
        ForeignKeyConstraint(
            ["owner_agent_id", "organization_id"],
            ["agent_instances.id", "agent_instances.organization_id"],
            ondelete="RESTRICT",
            name="fk_experience_extraction_jobs_owner_agent_org",
        ),
        Index("ix_experience_jobs_claim", "status", "next_attempt_at", "created_at"),
        Index("ix_experience_jobs_lease", "status", "lease_expires_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    source_run_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("agent_runs.id", ondelete="CASCADE"), nullable=False
    )
    source_agent_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("agent_instances.id", ondelete="RESTRICT"), nullable=False
    )
    owner_issuer: Mapped[str] = mapped_column(String(120), nullable=False)
    owner_subject_id: Mapped[str] = mapped_column(String(200), nullable=False)
    owner_actor_type: Mapped[str] = mapped_column(String(24), nullable=False)
    owner_model: Mapped[str] = mapped_column(
        String(24), default="legacy_human", server_default="legacy_human", nullable=False
    )
    owner_agent_id: Mapped[UUID | None] = mapped_column(Uuid)
    requested_by: Mapped[str] = mapped_column(String(200), nullable=False)
    extractor_version: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(
        String(24), default="queued", server_default="queued", nullable=False
    )
    idempotency_key: Mapped[str] = mapped_column(String(160), nullable=False)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3, server_default="3", nullable=False)
    lease_owner: Mapped[str | None] = mapped_column(String(200))
    lease_generation: Mapped[int] = mapped_column(
        BigInteger, default=0, server_default="0", nullable=False
    )
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_code: Mapped[str | None] = mapped_column(String(100))
    error_message: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Experience(TimestampMixin, Base):
    __tablename__ = "experiences"
    __table_args__ = (
        CheckConstraint(
            "experience_type IN ('execution_pattern', 'tool_usage_pattern', "
            "'failure_pattern', 'decision_pattern')"
        ),
        CheckConstraint(
            "status IN ('pending_review', 'accepted', 'rejected', 'archived')"
        ),
        CheckConstraint("confidence >= 0 AND confidence <= 1"),
        CheckConstraint("fingerprint_version IN (1, 2)", name="ck_experiences_fingerprint_version"),
        CheckConstraint("owner_model IN ('legacy_human', 'user_agent')", name="ck_experiences_owner_model"),
        CheckConstraint(
            "(owner_model = 'legacy_human' AND owner_agent_id IS NULL) OR "
            "(owner_model = 'user_agent' AND owner_agent_id IS NOT NULL)",
            name="ck_experiences_owner_model_agent",
        ),
        ForeignKeyConstraint(
            ["owner_agent_id", "organization_id"],
            ["agent_instances.id", "agent_instances.organization_id"],
            ondelete="RESTRICT",
            name="fk_experiences_owner_agent_org",
        ),
        UniqueConstraint("extraction_job_id", "fingerprint"),
        UniqueConstraint("id", "organization_id", name="uq_experiences_id_organization"),
        UniqueConstraint(
            "id", "organization_id", "owner_issuer", "owner_subject_id",
            "owner_actor_type", "source_agent_id",
            name="uq_experiences_candidate_provenance",
        ),
        Index(
            "uq_experiences_canonical_identity_v2",
            "organization_id",
            "owner_model",
            "owner_issuer",
            "owner_subject_id",
            "owner_actor_type",
            "source_agent_id",
            "experience_type",
            "fingerprint_version",
            "fingerprint",
            unique=True,
            postgresql_where=text("fingerprint_version = 2"),
        ),
        Index(
            "ix_experiences_owner_created",
            "organization_id",
            "owner_issuer",
            "owner_subject_id",
            "created_at",
        ),
        Index(
            "ix_experiences_owner_agent_created",
            "organization_id",
            "owner_model",
            "owner_agent_id",
            "created_at",
        ),
        Index("ix_experiences_agent_status", "organization_id", "source_agent_id", "status"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    extraction_job_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("experience_extraction_jobs.id", ondelete="CASCADE"), nullable=False
    )
    source_run_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("agent_runs.id", ondelete="CASCADE"), nullable=False
    )
    source_agent_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("agent_instances.id", ondelete="RESTRICT"), nullable=False
    )
    owner_issuer: Mapped[str] = mapped_column(String(120), nullable=False)
    owner_subject_id: Mapped[str] = mapped_column(String(200), nullable=False)
    owner_actor_type: Mapped[str] = mapped_column(String(24), nullable=False)
    owner_model: Mapped[str] = mapped_column(
        String(24), default="legacy_human", server_default="legacy_human", nullable=False
    )
    owner_agent_id: Mapped[UUID | None] = mapped_column(Uuid)
    experience_type: Mapped[str] = mapped_column(String(40), nullable=False)
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    details_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    confidence: Mapped[float] = mapped_column(nullable=False)
    status: Mapped[str] = mapped_column(
        String(24), default="pending_review", server_default="pending_review", nullable=False
    )
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    fingerprint_version: Mapped[int] = mapped_column(
        Integer, default=1, server_default="1", nullable=False
    )
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    extractor_version: Mapped[str] = mapped_column(String(40), nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1", nullable=False)


class ExperienceOccurrence(Base):
    """One immutable observation of a canonical Experience in a specific Run."""

    __tablename__ = "experience_occurrences"
    __table_args__ = (
        CheckConstraint(
            "fingerprint_version IN (1, 2)",
            name="ck_experience_occurrences_fingerprint_version",
        ),
        CheckConstraint(
            "observation_schema_version >= 0 AND "
            "((observation_schema_version = 0 AND observation_hash IS NULL) OR "
            "(observation_schema_version > 0 AND observation_hash IS NOT NULL "
            "AND length(observation_hash) = 64))",
            name="ck_experience_occurrence_observation_version_hash",
        ),
        UniqueConstraint("experience_id", "source_run_id"),
        UniqueConstraint("id", "organization_id", "experience_id"),
        Index(
            "ix_experience_occurrences_org_run",
            "organization_id",
            "source_run_id",
        ),
        Index(
            "uq_experience_occurrences_job_fingerprint",
            "extraction_job_id",
            "fingerprint_version",
            "fingerprint",
            unique=True,
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    experience_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("experiences.id", ondelete="CASCADE"), nullable=False
    )
    extraction_job_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("experience_extraction_jobs.id", ondelete="CASCADE"), nullable=False
    )
    source_run_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("agent_runs.id", ondelete="CASCADE"), nullable=False
    )
    source_agent_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("agent_instances.id", ondelete="RESTRICT"), nullable=False
    )
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    fingerprint_version: Mapped[int] = mapped_column(
        Integer, default=1, server_default="1", nullable=False
    )
    observation_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    observation_schema_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    observation_hash: Mapped[str | None] = mapped_column(String(64))
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class ExperienceEvidenceRef(Base):
    __tablename__ = "experience_evidence_refs"
    __table_args__ = (
        CheckConstraint(
            "source_type IN ('agent_run', 'agent_run_event', "
            "'agent_run_deliverable', 'agent_tool_call')"
        ),
        ForeignKeyConstraint(
            ["occurrence_id", "organization_id", "experience_id"],
            [
                "experience_occurrences.id",
                "experience_occurrences.organization_id",
                "experience_occurrences.experience_id",
            ],
            ondelete="CASCADE",
        ),
        UniqueConstraint("occurrence_id", "source_type", "source_id"),
        Index("ix_experience_evidence_org_source", "organization_id", "source_type", "source_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    experience_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("experiences.id", ondelete="CASCADE"), nullable=False
    )
    occurrence_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    source_type: Mapped[str] = mapped_column(String(40), nullable=False)
    source_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    source_event_type: Mapped[str | None] = mapped_column(String(100))
    source_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class ExperienceAssessment(Base):
    """Immutable, version-bound deterministic assessment of an Experience."""

    __tablename__ = "experience_assessments"
    __table_args__ = (
        CheckConstraint(
            "experience_version > 0 AND assessment_schema_version > 0",
            name="ck_experience_assessments_positive_versions",
        ),
        CheckConstraint(
            "length(content_hash) = 64 AND length(occurrence_set_hash) = 64 "
            "AND length(assessment_hash) = 64",
            name="ck_experience_assessments_hash_lengths",
        ),
        CheckConstraint(
            "score >= 0 AND score <= 100",
            name="ck_experience_assessments_score_range",
        ),
        CheckConstraint(
            "integrity_status IN ('verified', 'incomplete', 'failed')",
            name="ck_experience_assessments_integrity_status",
        ),
        CheckConstraint(
            "assessment_type IN ('deterministic')",
            name="ck_experience_assessments_type",
        ),
        CheckConstraint(
            "assessed_by_type IN ('system', 'human')",
            name="ck_experience_assessments_assessor_type",
        ),
        CheckConstraint(
            "length(trim(scoring_policy_version)) > 0 AND length(trim(assessed_by_id)) > 0",
            name="ck_experience_assessments_provenance_nonempty",
        ),
        ForeignKeyConstraint(
            ["experience_id", "organization_id"],
            ["experiences.id", "experiences.organization_id"],
            ondelete="CASCADE",
            name="fk_experience_assessments_experience_owner",
        ),
        UniqueConstraint(
            "organization_id",
            "experience_id",
            "experience_version",
            "content_hash",
            "occurrence_set_hash",
            "assessment_schema_version",
            "scoring_policy_version",
            name="uq_experience_assessments_target_policy",
        ),
        UniqueConstraint(
            "id", "organization_id", "experience_id", "experience_version",
            "content_hash", "occurrence_set_hash", "assessment_hash",
            "assessment_schema_version", "scoring_policy_version", "integrity_status",
            name="uq_experience_assessments_candidate_source",
        ),
        Index(
            "ix_experience_assessments_owner_history",
            "organization_id",
            "experience_id",
            "assessed_at",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    experience_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    experience_version: Mapped[int] = mapped_column(Integer, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    occurrence_set_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    assessment_schema_version: Mapped[int] = mapped_column(Integer, nullable=False)
    scoring_policy_version: Mapped[str] = mapped_column(String(80), nullable=False)
    assessment_type: Mapped[str] = mapped_column(String(24), nullable=False)
    assessment_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    score: Mapped[int] = mapped_column(Integer, nullable=False)
    dimension_scores_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    signals_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    evidence_snapshot_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    integrity_status: Mapped[str] = mapped_column(String(16), nullable=False)
    assessed_by_type: Mapped[str] = mapped_column(String(16), nullable=False)
    assessed_by_id: Mapped[str] = mapped_column(String(200), nullable=False)
    assessed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class SkillCandidate(TimestampMixin, Base):
    """Non-executable proposal bound to one exact Experience and Assessment snapshot."""

    __tablename__ = "skill_candidates"
    __table_args__ = (
        CheckConstraint(
            "status IN ('draft', 'in_review', 'approved_for_evaluation', "
            "'rejected', 'superseded', 'withdrawn')",
            name="ck_skill_candidates_status",
        ),
        CheckConstraint(
            "superseded_by_candidate_id IS NULL OR superseded_by_candidate_id <> id",
            name="ck_skill_candidates_successor_not_self",
        ),
        CheckConstraint(
            "length(trim(candidate_policy_version)) > 0 AND "
            "length(trim(owner_issuer)) > 0 AND length(trim(owner_subject_id)) > 0",
            name="ck_skill_candidates_provenance_nonempty",
        ),
        CheckConstraint(
            "source_experience_version > 0 AND source_assessment_schema_version > 0 "
            "AND current_revision > 0",
            name="ck_skill_candidates_positive_versions",
        ),
        CheckConstraint(
            "length(source_content_hash) = 64 AND length(source_occurrence_set_hash) = 64 "
            "AND length(source_assessment_hash) = 64",
            name="ck_skill_candidates_source_hash_lengths",
        ),
        CheckConstraint(
            "source_integrity_status = 'verified'",
            name="ck_skill_candidates_verified_source_only",
        ),
        CheckConstraint(
            "length(trim(created_by_issuer)) > 0 AND "
            "length(trim(created_by_subject_id)) > 0 AND created_by_actor_type = 'human'",
            name="ck_skill_candidates_human_creator",
        ),
        CheckConstraint(
            "length(trim(source_scoring_policy_version)) > 0",
            name="ck_skill_candidates_scoring_policy_nonempty",
        ),
        ForeignKeyConstraint(
            [
                "experience_id", "organization_id", "owner_issuer",
                "owner_subject_id", "owner_actor_type", "source_agent_id",
            ],
            [
                "experiences.id", "experiences.organization_id", "experiences.owner_issuer",
                "experiences.owner_subject_id", "experiences.owner_actor_type",
                "experiences.source_agent_id",
            ],
            ondelete="CASCADE",
            name="fk_skill_candidates_experience_provenance",
        ),
        ForeignKeyConstraint(
            ["source_agent_id", "organization_id"],
            ["agent_instances.id", "agent_instances.organization_id"],
            ondelete="CASCADE",
            name="fk_skill_candidates_source_agent_org",
        ),
        ForeignKeyConstraint(
            [
                "assessment_id", "organization_id", "experience_id",
                "source_experience_version", "source_content_hash",
                "source_occurrence_set_hash", "source_assessment_hash",
                "source_assessment_schema_version", "source_scoring_policy_version",
                "source_integrity_status",
            ],
            [
                "experience_assessments.id", "experience_assessments.organization_id",
                "experience_assessments.experience_id",
                "experience_assessments.experience_version",
                "experience_assessments.content_hash",
                "experience_assessments.occurrence_set_hash",
                "experience_assessments.assessment_hash",
                "experience_assessments.assessment_schema_version",
                "experience_assessments.scoring_policy_version",
                "experience_assessments.integrity_status",
            ],
            ondelete="CASCADE",
            name="fk_skill_candidates_assessment_snapshot",
        ),
        UniqueConstraint(
            "organization_id", "experience_id", "assessment_id", "candidate_policy_version",
            name="uq_skill_candidates_source_policy",
        ),
        UniqueConstraint(
            "organization_id", "idempotency_key",
            name="uq_skill_candidates_org_idempotency_key",
        ),
        CheckConstraint(
            "length(trim(idempotency_key)) BETWEEN 8 AND 160 AND "
            "idempotency_key = btrim(idempotency_key) AND "
            "idempotency_request_hash ~ '^[0-9a-f]{64}$'",
            name="ck_skill_candidates_idempotency",
        ),
        UniqueConstraint("id", "organization_id", name="uq_skill_candidates_id_org"),
        UniqueConstraint(
            "id", "organization_id", "owner_issuer", "owner_subject_id",
            name="uq_skill_candidates_id_org_owner",
        ),
        ForeignKeyConstraint(
            ["superseded_by_candidate_id", "organization_id"],
            ["skill_candidates.id", "skill_candidates.organization_id"],
            ondelete="RESTRICT",
            name="fk_skill_candidates_successor_same_org",
        ),
        ForeignKeyConstraint(
            ["id", "organization_id", "current_revision"],
            [
                "skill_candidate_revisions.candidate_id",
                "skill_candidate_revisions.organization_id",
                "skill_candidate_revisions.revision",
            ],
            deferrable=True,
            initially="DEFERRED",
            name="fk_skill_candidates_current_revision",
        ),
        Index(
            "ix_skill_candidates_owner_status_created",
            "organization_id", "owner_issuer", "owner_subject_id", "status", "created_at",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    experience_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    assessment_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    source_agent_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    owner_issuer: Mapped[str] = mapped_column(String(120), nullable=False)
    owner_subject_id: Mapped[str] = mapped_column(String(200), nullable=False)
    owner_actor_type: Mapped[str] = mapped_column(String(24), nullable=False)
    source_experience_version: Mapped[int] = mapped_column(Integer, nullable=False)
    source_content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    source_occurrence_set_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    source_assessment_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    source_assessment_schema_version: Mapped[int] = mapped_column(Integer, nullable=False)
    source_scoring_policy_version: Mapped[str] = mapped_column(String(80), nullable=False)
    source_integrity_status: Mapped[str] = mapped_column(String(16), nullable=False)
    candidate_policy_version: Mapped[str] = mapped_column(String(80), nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), default="draft", server_default="draft", nullable=False
    )
    current_revision: Mapped[int] = mapped_column(Integer, default=1, server_default="1", nullable=False)
    superseded_by_candidate_id: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)
    created_by_issuer: Mapped[str] = mapped_column(String(120), nullable=False)
    created_by_subject_id: Mapped[str] = mapped_column(String(200), nullable=False)
    created_by_actor_type: Mapped[str] = mapped_column(String(24), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(160), nullable=False)
    idempotency_request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class SkillCandidateRevision(Base):
    """Immutable, content-addressed, non-executable Skill Candidate proposal revision."""

    __tablename__ = "skill_candidate_revisions"
    __table_args__ = (
        CheckConstraint("revision > 0 AND schema_version > 0", name="ck_skill_candidate_revisions_versions"),
        CheckConstraint("length(content_hash) = 64", name="ck_skill_candidate_revisions_hash_length"),
        CheckConstraint(
            "length(trim(created_by_issuer)) > 0 AND "
            "length(trim(created_by_subject_id)) > 0 AND created_by_actor_type = 'human'",
            name="ck_skill_candidate_revisions_human_author",
        ),
        ForeignKeyConstraint(
            ["candidate_id", "organization_id"],
            ["skill_candidates.id", "skill_candidates.organization_id"],
            ondelete="CASCADE",
            name="fk_skill_candidate_revisions_candidate_owner",
        ),
        UniqueConstraint(
            "candidate_id", "organization_id", "revision",
            name="uq_skill_candidate_revisions_number",
        ),
        UniqueConstraint(
            "id", "organization_id", "candidate_id",
            name="uq_skill_candidate_revisions_id_owner",
        ),
        UniqueConstraint(
            "id", "organization_id", "candidate_id", "revision",
            name="uq_skill_candidate_revisions_id_owner_number",
        ),
        Index(
            "ix_skill_candidate_revisions_candidate_created",
            "organization_id", "candidate_id", "created_at",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    candidate_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    schema_version: Mapped[int] = mapped_column(Integer, nullable=False)
    proposal_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_by_issuer: Mapped[str] = mapped_column(String(120), nullable=False)
    created_by_subject_id: Mapped[str] = mapped_column(String(200), nullable=False)
    created_by_actor_type: Mapped[str] = mapped_column(String(24), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class SkillCandidateDecision(Base):
    """Append-only human decision/audit record for a specific candidate revision."""

    __tablename__ = "skill_candidate_decisions"
    __table_args__ = (
        CheckConstraint(
            "decision_type IN ('submitted', 'revised', 'approved_for_evaluation', "
            "'rejected', 'superseded', 'withdrawn')",
            name="ck_skill_candidate_decisions_type",
        ),
        CheckConstraint("expected_revision > 0", name="ck_skill_candidate_decisions_revision"),
        CheckConstraint(
            "length(trim(actor_issuer)) > 0 AND length(trim(actor_subject_id)) > 0 "
            "AND actor_type = 'human'",
            name="ck_skill_candidate_decisions_human_actor",
        ),
        CheckConstraint(
            "decision_type != 'rejected' OR length(trim(coalesce(reason, ''))) > 0",
            name="ck_skill_candidate_decisions_rejection_reason",
        ),
        CheckConstraint(
            "(command_idempotency_key IS NULL AND command_request_hash IS NULL) OR "
            "(length(trim(command_idempotency_key)) BETWEEN 8 AND 160 AND "
            "command_idempotency_key = btrim(command_idempotency_key) AND "
            "command_request_hash ~ '^[0-9a-f]{64}$')",
            name="ck_skill_candidate_decisions_idempotency",
        ),
        ForeignKeyConstraint(
            ["candidate_id", "organization_id"],
            ["skill_candidates.id", "skill_candidates.organization_id"],
            ondelete="CASCADE",
            name="fk_skill_candidate_decisions_candidate_owner",
        ),
        ForeignKeyConstraint(
            ["revision_id", "organization_id", "candidate_id", "expected_revision"],
            [
                "skill_candidate_revisions.id",
                "skill_candidate_revisions.organization_id",
                "skill_candidate_revisions.candidate_id",
                "skill_candidate_revisions.revision",
            ],
            ondelete="CASCADE",
            name="fk_skill_candidate_decisions_revision_owner",
        ),
        Index(
            "uq_skill_candidate_decisions_command_idempotency",
            "organization_id", "candidate_id", "command_idempotency_key",
            unique=True,
            postgresql_where=text("command_idempotency_key IS NOT NULL"),
        ),
        Index(
            "ix_skill_candidate_decisions_history",
            "organization_id", "candidate_id", "created_at",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    candidate_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    revision_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    expected_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    decision_type: Mapped[str] = mapped_column(String(32), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text)
    actor_issuer: Mapped[str] = mapped_column(String(120), nullable=False)
    actor_subject_id: Mapped[str] = mapped_column(String(200), nullable=False)
    actor_type: Mapped[str] = mapped_column(String(24), nullable=False)
    command_idempotency_key: Mapped[str | None] = mapped_column(String(160), nullable=True)
    command_request_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class SkillCandidateReviewGrant(Base):
    """Owner-issued, revocable delegation allowing one named human to review a Candidate."""

    __tablename__ = "skill_candidate_review_grants"
    __table_args__ = (
        CheckConstraint(
            "length(trim(owner_issuer)) > 0 AND length(trim(owner_subject_id)) > 0 "
            "AND length(trim(reviewer_issuer)) > 0 AND length(trim(reviewer_subject_id)) > 0 "
            "AND (owner_issuer <> reviewer_issuer OR owner_subject_id <> reviewer_subject_id)",
            name="ck_skill_candidate_review_grants_distinct_humans",
        ),
        CheckConstraint(
            "(status = 'active' AND revoked_at IS NULL AND revoked_by_issuer IS NULL "
            "AND revoked_by_subject_id IS NULL) OR "
            "(status = 'revoked' AND revoked_at IS NOT NULL "
            "AND revoked_by_issuer IS NOT NULL AND revoked_by_subject_id IS NOT NULL)",
            name="ck_skill_candidate_review_grants_revocation",
        ),
        ForeignKeyConstraint(
            ["candidate_id", "organization_id", "owner_issuer", "owner_subject_id"],
            [
                "skill_candidates.id", "skill_candidates.organization_id",
                "skill_candidates.owner_issuer", "skill_candidates.owner_subject_id",
            ],
            ondelete="CASCADE",
            name="fk_skill_candidate_review_grants_candidate_owner",
        ),
        Index(
            "uq_skill_candidate_review_grants_active_reviewer",
            "organization_id", "candidate_id", "reviewer_issuer", "reviewer_subject_id",
            unique=True,
            postgresql_where=text("status = 'active'"),
        ),
        Index(
            "ix_skill_candidate_review_grants_active",
            "organization_id", "candidate_id", "status",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    candidate_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    owner_issuer: Mapped[str] = mapped_column(String(120), nullable=False)
    owner_subject_id: Mapped[str] = mapped_column(String(200), nullable=False)
    reviewer_issuer: Mapped[str] = mapped_column(String(120), nullable=False)
    reviewer_subject_id: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="active", server_default="active", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_by_issuer: Mapped[str | None] = mapped_column(String(120))
    revoked_by_subject_id: Mapped[str | None] = mapped_column(String(200))


class SkillCandidatePolicy(TimestampMixin, Base):
    """Immutable organization-scoped eligibility thresholds with governed status."""

    __tablename__ = "skill_candidate_policies"
    __table_args__ = (
        CheckConstraint(
            "status IN ('draft', 'approved', 'disabled')",
            name="ck_skill_candidate_policies_status",
        ),
        CheckConstraint(
            "revision > 0 AND min_occurrences BETWEEN 1 AND 500 "
            "AND min_score BETWEEN 0 AND 100",
            name="ck_skill_candidate_policies_bounds",
        ),
        CheckConstraint(
            "length(trim(version)) > 0 AND length(trim(created_by_issuer)) > 0 "
            "AND length(trim(created_by_subject_id)) > 0 "
            "AND created_by_actor_type = 'human'",
            name="ck_skill_candidate_policies_creator",
        ),
        CheckConstraint(
            "json_typeof(allowed_scoring_policy_versions) = 'array' "
            "AND json_array_length(allowed_scoring_policy_versions) BETWEEN 1 AND 20",
            name="ck_skill_candidate_policies_scoring_versions",
        ),
        CheckConstraint(
            "(status = 'draft' AND approved_by_issuer IS NULL "
            "AND approved_by_subject_id IS NULL AND approved_by_actor_type IS NULL) "
            "OR (status IN ('approved', 'disabled') "
            "AND approved_by_issuer IS NOT NULL "
            "AND approved_by_subject_id IS NOT NULL "
            "AND length(trim(approved_by_issuer)) > 0 "
            "AND length(trim(approved_by_subject_id)) > 0 "
            "AND approved_by_actor_type = 'human')",
            name="ck_skill_candidate_policies_approval_identity",
        ),
        CheckConstraint(
            "approved_by_issuer IS NULL OR "
            "(approved_by_subject_id IS NOT NULL AND "
            "(approved_by_issuer <> created_by_issuer OR "
            "approved_by_subject_id <> created_by_subject_id))",
            name="ck_skill_candidate_policies_separate_approver",
        ),
        ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            ondelete="CASCADE",
            name="fk_skill_candidate_policies_organization",
        ),
        UniqueConstraint(
            "organization_id", "version",
            name="uq_skill_candidate_policies_org_version",
        ),
        UniqueConstraint(
            "id", "organization_id", "version",
            name="uq_skill_candidate_policies_id_org_version",
        ),
        Index(
            "ix_skill_candidate_policies_org_status",
            "organization_id", "status", "created_at",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    version: Mapped[str] = mapped_column(String(80), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), default="draft", server_default="draft", nullable=False
    )
    revision: Mapped[int] = mapped_column(
        Integer, default=1, server_default="1", nullable=False
    )
    min_occurrences: Mapped[int] = mapped_column(Integer, nullable=False)
    min_score: Mapped[int] = mapped_column(Integer, nullable=False)
    allowed_scoring_policy_versions: Mapped[list] = mapped_column(
        JSON, nullable=False
    )
    created_by_issuer: Mapped[str] = mapped_column(String(120), nullable=False)
    created_by_subject_id: Mapped[str] = mapped_column(String(200), nullable=False)
    created_by_actor_type: Mapped[str] = mapped_column(String(24), nullable=False)
    approved_by_issuer: Mapped[str | None] = mapped_column(String(120))
    approved_by_subject_id: Mapped[str | None] = mapped_column(String(200))
    approved_by_actor_type: Mapped[str | None] = mapped_column(String(24))


class SkillCandidatePolicyDecision(Base):
    """Append-only approval/disable decision for one exact policy revision."""

    __tablename__ = "skill_candidate_policy_decisions"
    __table_args__ = (
        CheckConstraint(
            "decision_type IN ('approved', 'disabled')",
            name="ck_skill_candidate_policy_decisions_type",
        ),
        CheckConstraint(
            "policy_revision > 1 AND length(trim(actor_issuer)) > 0 "
            "AND length(trim(actor_subject_id)) > 0 AND actor_type = 'human'",
            name="ck_skill_candidate_policy_decisions_actor",
        ),
        CheckConstraint(
            "decision_type != 'disabled' OR length(trim(coalesce(reason, ''))) > 0",
            name="ck_skill_candidate_policy_decisions_disable_reason",
        ),
        ForeignKeyConstraint(
            ["policy_id", "organization_id", "policy_version"],
            [
                "skill_candidate_policies.id",
                "skill_candidate_policies.organization_id",
                "skill_candidate_policies.version",
            ],
            ondelete="CASCADE",
            name="fk_skill_candidate_policy_decisions_policy",
        ),
        UniqueConstraint(
            "policy_id", "policy_revision",
            name="uq_skill_candidate_policy_decisions_revision",
        ),
        Index(
            "ix_skill_candidate_policy_decisions_history",
            "organization_id", "policy_id", "created_at",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    policy_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    policy_version: Mapped[str] = mapped_column(String(80), nullable=False)
    policy_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    decision_type: Mapped[str] = mapped_column(String(16), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text)
    actor_issuer: Mapped[str] = mapped_column(String(120), nullable=False)
    actor_subject_id: Mapped[str] = mapped_column(String(200), nullable=False)
    actor_type: Mapped[str] = mapped_column(String(24), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class SkillCandidateEvaluation(Base):
    """Fenced execution aggregate for one exact Candidate revision and suite snapshot."""

    __tablename__ = "skill_candidate_evaluations"
    __table_args__ = (
        CheckConstraint(
            "status IN ('queued', 'running', 'retry_wait', 'passed', 'failed', "
            "'inconclusive', 'invalidated')",
            name="ck_skill_candidate_evaluations_status",
        ),
        CheckConstraint(
            "attempt_count >= 0 AND max_attempts BETWEEN 1 AND 5 "
            "AND lease_generation >= 0",
            name="ck_skill_candidate_evaluations_attempts",
        ),
        CheckConstraint(
            "length(idempotency_key) BETWEEN 8 AND 160 "
            "AND idempotency_key = btrim(idempotency_key) "
            "AND length(request_hash) = 64",
            name="ck_skill_candidate_evaluations_idempotency",
        ),
        CheckConstraint(
            "length(candidate_content_hash) = 64 AND length(suite_hash) = 64 "
            "AND length(fixture_set_hash) = 64",
            name="ck_skill_candidate_evaluations_hashes",
        ),
        CheckConstraint(
            "(status = 'running' AND lease_owner IS NOT NULL AND lease_expires_at IS NOT NULL) "
            "OR (status <> 'running' AND lease_owner IS NULL AND lease_expires_at IS NULL)",
            name="ck_skill_candidate_evaluations_lease",
        ),
        CheckConstraint(
            "(status IN ('passed', 'failed', 'inconclusive', 'invalidated') "
            "AND result_json IS NOT NULL AND result_hash IS NOT NULL AND completed_at IS NOT NULL) "
            "OR (status IN ('queued', 'running', 'retry_wait') "
            "AND result_json IS NULL AND result_hash IS NULL AND completed_at IS NULL)",
            name="ck_skill_candidate_evaluations_terminal_result",
        ),
        ForeignKeyConstraint(
            ["candidate_id", "organization_id"],
            ["skill_candidates.id", "skill_candidates.organization_id"],
            ondelete="CASCADE",
            name="fk_skill_candidate_evaluations_candidate",
        ),
        ForeignKeyConstraint(
            ["revision_id", "organization_id", "candidate_id", "candidate_revision"],
            [
                "skill_candidate_revisions.id",
                "skill_candidate_revisions.organization_id",
                "skill_candidate_revisions.candidate_id",
                "skill_candidate_revisions.revision",
            ],
            ondelete="CASCADE",
            name="fk_skill_candidate_evaluations_revision",
        ),
        UniqueConstraint(
            "id", "organization_id",
            name="uq_skill_candidate_evaluations_id_org",
        ),
        UniqueConstraint(
            "organization_id", "candidate_id", "idempotency_key",
            name="uq_skill_candidate_evaluations_idempotency",
        ),
        Index(
            "ix_skill_candidate_evaluations_queue",
            "status", "next_attempt_at", "created_at",
        ),
        Index(
            "ix_skill_candidate_evaluations_candidate_history",
            "organization_id", "candidate_id", "created_at",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    candidate_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    revision_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    candidate_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    candidate_content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    suite_version: Mapped[str] = mapped_column(String(80), nullable=False)
    suite_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    fixture_set_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(
        String(24), default="queued", server_default="queued", nullable=False
    )
    idempotency_key: Mapped[str] = mapped_column(String(160), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    attempt_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    max_attempts: Mapped[int] = mapped_column(
        Integer, default=3, server_default="3", nullable=False
    )
    lease_owner: Mapped[str | None] = mapped_column(String(200))
    lease_generation: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    result_json: Mapped[dict | None] = mapped_column(JSON)
    result_hash: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class SkillCandidateEvaluationCheck(Base):
    """Append-only deterministic check result emitted by one Evaluation."""

    __tablename__ = "skill_candidate_evaluation_checks"
    __table_args__ = (
        CheckConstraint(
            "status IN ('passed', 'failed')",
            name="ck_skill_candidate_evaluation_checks_status",
        ),
        CheckConstraint(
            "length(check_key) BETWEEN 1 AND 120 AND "
            "length(diagnostic_code) BETWEEN 1 AND 120",
            name="ck_skill_candidate_evaluation_checks_key",
        ),
        ForeignKeyConstraint(
            ["evaluation_id", "organization_id"],
            [
                "skill_candidate_evaluations.id",
                "skill_candidate_evaluations.organization_id",
            ],
            ondelete="CASCADE",
            name="fk_skill_candidate_evaluation_checks_evaluation",
        ),
        UniqueConstraint(
            "evaluation_id", "check_key",
            name="uq_skill_candidate_evaluation_checks_key",
        ),
        Index(
            "ix_skill_candidate_evaluation_checks_org",
            "organization_id", "evaluation_id",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    evaluation_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    check_key: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    diagnostic_code: Mapped[str] = mapped_column(String(120), nullable=False)
    input_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    output_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


# Import the separately maintained review aggregates after Base and core models exist.
import orgos_api.candidate_review_models  # noqa: E402, F401
import orgos_api.skill_release_governance_models  # noqa: E402, F401
import orgos_api.skill_release_models  # noqa: E402, F401
