# Phase 2.3: Agent Execution Runtime

## Goal

Execute an assigned task through a durable, observable Agent run and produce a reviewable deliverable.

> This document records the original Agent Runtime delivery slice. The implementation has since advanced to provider tool calling, governed Tool Runtime integration, recovery, and security controls. Use [Current System Status](../engineering/current-system-status.md) for the merged mainline baseline.

## Architecture

- PostgreSQL is the source of truth for Task, AgentRun, AgentRunEvent and AgentRunDeliverable.
- PostgreSQL queue uses `FOR UPDATE SKIP LOCKED`, lease owner/expiry, attempt count and retry schedule.
- Run has an idempotency key and action hash. Approval is bound to the exact task/Agent scope and rechecked before enqueue and claim.
- Low/medium runs queue directly. High/critical runs wait for explicit human approval.
- Provider adapters receive constrained task/agent context. Credentials come from environment, never Agent config.
- The initial provider path returned Markdown only. Later Phase 2.4.1 adds bounded, sequential provider tool calling through the existing Tool Runtime; agents do not invoke tools outside that governed path.
- Success moves Task ready → running → review. Terminal failure moves running → failed.

## API

- POST/GET `/api/v1/organizations/{org}/tasks/{task}/execution-runs`
- POST `.../execution-runs/{run}/approval`
- GET `.../execution-runs/{run}/events`
- GET `.../execution-runs/{run}/deliverables`

## Current mainline behavior

- Durable Agent Runs, provider adapters, worker leases/retries, event history and Markdown deliverables are implemented.
- OpenAI-compatible provider function calling is implemented in the later Tool Calling Integration slice. Tool definitions are projected from enabled registry entries and Agent grants, and calls are routed through the existing Tool Runtime with sequential execution and bounded loop controls.
- Runtime governance includes approvals, cancellation requests, retry controls, organization pause, active-run limits and budget policy.
- Signed API authentication/tenant authorization and run-scoped worker identity delegation are enforced on the merged mainline paths described in [Phase A](../security/api-authentication-phase-a.md) and [Worker Identity Delegation](../security/worker-identity-delegation.md).
- Recovery and replay safeguards are described in [Phase 2.4.3](phase-2-4-3-tool-runtime-recovery-operator-intervention.md) and [Phase 2.4.3.1](phase-2-4-3-1-recovery-verification-replay-safety.md).

## Boundaries

- Resource-level authorization coverage remains partial; global identity-provider revocation and Sandbox identity isolation are not complete on main.
- A running provider request cannot be reliably interrupted after the external provider has accepted it. A revoked/cancelled result is discarded when the request returns.
- The Python sandbox remains experimental and is not a hardened hostile-code or production multi-tenant boundary.
- The non-local deployment guard remains enabled. Do not expose the service to untrusted networks or users.

See [Current System Status](../engineering/current-system-status.md) for exact maturity labels and the in-progress [Phase A.3 Draft PR](https://github.com/ZXQ1227/orgos/pull/23).
