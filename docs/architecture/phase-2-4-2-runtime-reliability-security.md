# Phase 2.4.2: Runtime Reliability & Security

## Scope

This phase hardens the Phase 2.4.1 Tool Runtime in three areas:

1. Worker lease renewal, fencing, and recovery.
2. Signed human approval identity, organization/Agent permission boundaries, and immutable approval evidence.
3. Explicit retry-safety semantics, stable idempotency keys, bounded execution time, and unknown-outcome handling.

> This is a historical phase specification. Later Phase A work expanded API authentication, tenant authorization, worker identity delegation, and per-run revocation. See [Current System Status](../engineering/current-system-status.md) for the merged mainline baseline.

## Worker lease protocol

- A claimed ToolCall receives a worker ID, monotonically increasing lease_generation, heartbeat timestamp, and expiry.
- The worker renews the lease every TOOL_LEASE_HEARTBEAT_SECONDS using an independent database session.
- The lease is valid only while status is running, owner and generation match, and expiry is in the future.
- Tool execution does not hold a row-level lock across the external call. The result commit re-reads lease fields and uses the generation as a fencing token.
- A worker that lost its lease cannot commit its result, even if it later returns from the executor.
- Default configuration: 180-second lease, 30-second heartbeat. Keep executor timeouts below the lease duration; heartbeat continues during supported long-running calls.

## Recovery and retry semantics

Tool definitions and ToolCall snapshots expose side_effect_mode:

| Mode | Recovery behavior |
| --- | --- |
| pure | Expired execution may be safely re-queued. |
| idempotent | Only safe when the executor forwards the stable ToolCall idempotency key to a downstream system that enforces it. Not automatically replayed by the current runtime. |
| non_idempotent | Expired or timed-out execution becomes unknown_outcome; never automatically replayed. |

- ToolCall idempotency keys are unique within an organization and bound to run, tool code, and input hash. Reusing a key with different request data returns HTTP 409.
- The existing calculator is classified as pure. Python sandbox is non_idempotent by default.
- unknown_outcome means the runtime cannot prove whether the external operation took effect. It is not equivalent to failure.
- An operator must reconcile the downstream system before creating a new action. Do not retry by changing the idempotency key until the previous outcome is known.
- HTTP execution timeouts are recorded as unknown_outcome, because a timeout does not prove that the remote executor stopped.

## Approval identity and permission boundaries

The initial Tool Runtime phase protected selected write operations using signed HS256 JWTs. The current mainline applies centralized signed bearer-token authentication and route permission mapping to all business HTTP routes under `/api/v1`; see [Phase A API Authentication](../security/api-authentication-phase-a.md).

The token issuer/identity service remains external to this repository. OrgOS validates signed claims; it does not create user accounts, login, MFA, or mint access tokens. Key IDs and overlapping key rotation are not yet implemented.

## Immutable approval evidence

Approval records bind the following snapshot into approval_scope_hash:

- Organization, AgentRun, Agent.
- Tool code and exact tool version.
- Canonical input SHA-256.
- Risk level and approval requirement.
- Side-effect mode.
- Exact AgentToolGrant ID and grant revision.

At execution time, the runtime recomputes the hash and checks it against the approval record. Approval expires after 15 minutes. Revoking or re-issuing a grant increments its revision and invalidates earlier approvals. Audit events record the actor ID and scope hash.

## Current boundaries

- Organization scope and route permissions are enforced centrally for business HTTP routes. Resource-level authorization is partial and cross-tenant negative coverage continues to expand.
- Signed run-scoped worker delegation and per-run revocation are enforced on current Agent/Tool execution and recovery replay paths.
- Global subject/session/token revocation, complete Sandbox identity isolation, and further execution-boundary race verification are being advanced in [Draft PR #23](https://github.com/ZXQ1227/orgos/pull/23); these changes are not part of main until merged.
- Tool executor adapters must implement their own downstream idempotency contract before a tool can safely use side_effect_mode=idempotent.
- Lease fencing prevents stale database writes; it cannot cancel an external side effect already in flight.
- The Python sandbox remains experimental and is not a hardened hostile-code security boundary. The non-local deployment guard remains enabled.

## Migrations

- 0009_tool_lease_fencing: heartbeat and fencing generation.
- 0010_tool_approval_scope: immutable approval scope hash.
- 0011_tool_side_effect_mode: retry-safety policy snapshot.
- 0012_tool_grant_revision: grant revision for approval invalidation.
