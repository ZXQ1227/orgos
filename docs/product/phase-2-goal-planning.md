# Phase 2 · Goal understanding, planning and controlled task creation

## Product outcome
A human can submit a business goal, have a configured LLM interpret it and propose a structured task plan, review/edit the plan and role assignments, approve the exact plan version, and apply it into persisted backlog tasks.

## Workflow
1. Goal + company context + departments/roles -> LLM planner.
2. LLM returns interpretation, summary, assumptions, risks and 1-30 task proposals.
3. Server validates schema, role codes, dependency indexes and acyclic graph.
4. Proposal is stored as pending_approval with a SHA-256 hash over canonical JSON.
5. Human can revise the proposal. Every revision recalculates the hash.
6. Human approves/rejects with the exact current hash. Approval is an immutable record bound to that hash.
7. Apply creates backlog tasks and dependencies in one database transaction. Applying twice is idempotent.
8. No Agent execution, external side effect, or task start is triggered.

## LLM integration
- OpenAI-compatible Chat Completions endpoint configured via PLANNER_API_BASE_URL, PLANNER_API_KEY, PLANNER_MODEL and PLANNER_TIMEOUT_SECONDS.
- No silent stub/fallback. Missing configuration returns HTTP 503.
- Model output is treated as untrusted input and validated server-side.
- Prompt context includes organization profile, current goal and success metrics, departments, role responsibilities, and optional additional context.
- Provider errors or malformed output do not persist a proposal.

## Approval and governance
- Approval binds to exact plan content hash; stale approvals are rejected.
- Task creation only happens after an approval record for the current hash.
- Role assignments must refer to roles in the same organization.
- Dependencies are zero-based task references, validated for bounds, duplicates, self-links and cycles.
- Plan application is atomic and idempotent.
- Audit events record proposed, revised, approved/rejected and applied transitions.

## Explicit non-goals
- No autonomous agent/tool execution.
- No execution runs, budget metering, spend authorization or runtime policy gateway.
- No authentication/RBAC in this phase. The current local-development actor marker is not a security identity; do not expose this service publicly until authentication and organization authorization ship.
- No claim that a model-generated plan is correct. Human review remains mandatory.

## Configuration
Set the following environment variables for the API:
- PLANNER_API_BASE_URL (defaults to https://api.openai.com/v1)
- PLANNER_API_KEY (required)
- PLANNER_MODEL (required)
- PLANNER_TIMEOUT_SECONDS (defaults to 45)
