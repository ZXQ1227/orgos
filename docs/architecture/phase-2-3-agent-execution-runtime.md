# Phase 2.3: Agent Execution Runtime

## Goal
Execute an assigned task through a durable, observable Agent run and produce a reviewable deliverable.

## Architecture
- PostgreSQL is the source of truth for Task, AgentRun, AgentRunEvent and AgentRunDeliverable.
- PostgreSQL queue uses `FOR UPDATE SKIP LOCKED`, lease owner/expiry, attempt count and retry schedule.
- Run has an idempotency key and action hash. Approval is bound to the exact task/Agent scope and rechecked before enqueue and claim.
- Low/medium runs queue directly. High/critical runs wait for explicit human approval.
- Provider adapters receive constrained task/agent context. Credentials come from environment, never Agent config.
- The first provider only returns Markdown. No tool execution or external side effects are enabled.
- Success moves Task ready → running → review. Terminal failure moves running → failed.

## API
- POST/GET `/api/v1/organizations/{org}/tasks/{task}/execution-runs`
- POST `.../execution-runs/{run}/approval`
- GET `.../execution-runs/{run}/events`
- GET `.../execution-runs/{run}/deliverables`

## Explicit limits
No lease heartbeat, in-flight cancellation, token/cost ledger, tool registry, sandbox, streaming, multi-agent delegation, or production authentication. Local actor remains `human:local-dev`; do not expose publicly.
