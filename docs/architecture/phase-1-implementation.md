# Phase 1 Implementation: Organization Core

## Scope

Phase 1 establishes the persistent company structure and the first accountable work graph. It does not start agents, call model providers, execute tools or expose a public multi-tenant service.

## Implemented aggregates

- Organization: tenant/root boundary.
- Department: organization-scoped hierarchy.
- Role: reusable responsibility and authority definition, separate from an agent runtime.
- AgentInstance: configured runtime identity assigned to one role.
- Goal: business outcome and success metrics.
- Task: owned work item with acceptance criteria, budget ceiling and lifecycle.
- TaskDependency: directed prerequisite edge.
- AuditEvent: append-only-by-application event record for mutations.

## Invariants enforced by the API

- Department parents and role departments must belong to the same organization.
- Agent roles and task owners must belong to the same organization.
- A task cannot start without an accountable role or agent owner.
- Task status changes use the domain state machine.
- A task cannot depend on itself or create a dependency cycle.
- Every task requires at least one acceptance criterion.
- Mutations append audit events in the same database transaction.

## API surface

- POST/GET /api/v1/organizations
- GET /api/v1/organizations/{id}
- POST/GET /api/v1/organizations/{id}/departments
- POST/GET /api/v1/organizations/{id}/roles
- POST/GET /api/v1/organizations/{id}/agents
- POST/GET /api/v1/organizations/{id}/goals
- POST/GET /api/v1/organizations/{id}/tasks
- POST /api/v1/organizations/{id}/tasks/{task_id}/transitions
- POST /api/v1/organizations/{id}/tasks/{task_id}/dependencies/{depends_on_id}
- GET /api/v1/organizations/{id}/audit-events

## Persistence

Alembic revision 0001_phase1_core creates the initial PostgreSQL schema. The API container runs alembic upgrade head before starting Uvicorn. PostgreSQL remains the business source of truth.

## Explicit limitations

- Authentication and authorization are not implemented. Audit actors are recorded as api:unauthenticated; caller-supplied actor identity is not trusted.
- The API must remain local/development-only until authentication, tenant authorization, rate limiting, backup/restore and security review are complete.
- AuditEvent is append-only by application convention only. Database-level mutation prevention and tamper-evident chaining are future work.
- Role authority_scope and risk_ceiling are stored definitions, not yet enforced by an execution gateway.
- Budget limits are recorded on tasks but not yet metered/enforced.
- AgentInstance is configuration metadata only; no agent execution provider is connected.
- Task dependency edges are cycle-checked on creation; concurrent edge creation requires a database-level serialization strategy before high-concurrency use.
