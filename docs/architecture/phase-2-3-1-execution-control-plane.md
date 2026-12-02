# Phase 2.3.1: Execution Console and Runtime Governance

## Scope

This phase adds an operator-facing execution control plane and server-enforced runtime policy around Phase 2.3 AgentRun.

> This document records the Phase 2.3.1 design and delivery slice. The implementation has since advanced. For the merged repository baseline, use [Current System Status](../engineering/current-system-status.md); later Tool Runtime and security phases supersede the original limitations below.

## Console

Route: `/execution`

- Company execution overview: run status, pending approvals, usage totals, failed runs, ready assigned tasks.
- Run inspector: status, risk, Agent, attempt count, token usage, cost, error, approval reason, event timeline and deliverables.
- Human controls: approve/reject high-risk runs, request cancellation, manually retry terminal failed/cancelled runs.
- Governance: pause/resume new execution, monthly budget, per-run cap and organization active-run limit.

The page polls the API every 10 seconds. It is an operator console, not an authorization boundary.

## Runtime governance

- Organization policy is stored in `organization_runtime_policies`.
- Model usage is append-only in `agent_usage_records`, unique by (run_id, attempt_number).
- Run aggregates keep cumulative token usage and priced cost across attempts.
- Currency is USD. Money is stored as integer micro-USD (1 USD = 1,000,000 micros).
- Pricing comes from server-side environment configuration:
  - `AGENT_RUNTIME_INPUT_PRICE_PER_1M_MICROS`
  - `AGENT_RUNTIME_OUTPUT_PRICE_PER_1M_MICROS`
- The provider must return token usage to calculate actual cost. Missing usage is treated as unpriced, never as zero (except deterministic MockProvider which explicitly reports zero tokens).
- Enabling a monetary budget requires both model prices and a per-run maximum. Monthly budget reservations conservatively reserve the full per-run maximum for each active run.
- Unpriced terminal runs block subsequent monthly-budgeted executions until usage is reconciled. The current UI reports them; no manual reconciliation endpoint exists yet.
- Actual cumulative run cost above the per-run cap fails the run and rejects the deliverable. The provider call has already occurred and is still accounted for.
- A paused organization cannot create new runs or have workers claim queued work.
- Organization active-run limit is enforced at creation and worker claim. Database row locking and PostgreSQL queue claiming remain authoritative.

## Operator controls

- Cancel queued, approval-waiting and retry-waiting runs immediately.
- Cancel running runs by setting a durable cancellation request. The provider call is not interrupted mid-flight; its output is discarded after the call returns, while known usage is recorded.
- Manual retry reuses the Run record, retains the attempt history, increases the retry allowance by three attempts and requires fresh approval for high/critical risk.
- Every policy change, approval, cancellation, retry and completion is auditable.

## API

- `GET /api/v1/organizations/{org}/execution-runs`
- `GET /api/v1/organizations/{org}/runtime-policy`
- `PUT /api/v1/organizations/{org}/runtime-policy`
- `GET /api/v1/organizations/{org}/runtime-usage`
- `POST /api/v1/organizations/{org}/execution-runs/{run}/cancel`
- `POST /api/v1/organizations/{org}/execution-runs/{run}/retry`
- `GET /api/v1/organizations/{org}/execution-runs/{run}/events`
- `GET /api/v1/organizations/{org}/execution-runs/{run}/deliverables`

Existing task-scoped run creation and approval endpoints remain available.

## Current limitations

- Authentication and tenant authorization are now enforced centrally for business HTTP routes under `/api/v1`; resource-level authorization remains partial. See [Phase A API authentication](../security/api-authentication-phase-a.md) and [Current System Status](../engineering/current-system-status.md).
- Cancellation of a running provider turn is cooperative: an already accepted provider request is not interrupted mid-flight; its result is discarded after the request returns.
- Provider prices are manually configured snapshots, not fetched dynamically. Confirm the provider's current published pricing before setting them.
- No billing reconciliation, credits, currency conversion, per-Agent quotas, budget alerts or scheduled budget reset job. Monthly periods are calculated from UTC calendar months.
- No streaming token events or live logs; event visibility is persisted after discrete state transitions.
- Tool execution and sandboxing are delivered by later Phase 2.4 slices; see [Agent Tool Runtime and Sandbox](phase-2-4-agent-tool-runtime-sandbox.md).
