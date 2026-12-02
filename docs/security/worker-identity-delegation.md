# Worker Identity Delegation

## Purpose

An Agent Run is initiated by an authenticated API principal and later executed by a separate worker process. The worker must not silently become an anonymous system actor or inherit ambient API credentials. This document describes the run-scoped delegation used by the execution and Tool Worker paths.

## Delegation contract

When an authenticated principal creates an executable run, the API persists a signed delegation envelope on the Agent Run:

- issuer: `orgos`
- audience: `orgos-worker`
- subject and actor type copied from the verified API principal
- exactly one organization, the run's organization
- exactly one Agent, the run's assigned Agent
- the initiating principal's permission set
- run ID, issue time, expiry, and unique delegation ID (`jti`)
- HMAC-SHA256 signature using `API_ACCESS_TOKEN_SECRET`, with `APPROVAL_TOKEN_SECRET` retained as a compatibility fallback

The payload is immutable for the lifetime of the run. The signature is checked against the run's actual ID, organization ID, and Agent ID before the execution worker claims a run, before execution begins, before the Tool Worker claims a Tool Call, and again immediately before Tool execution. A separate persisted revocation state can invalidate the signed payload without modifying its signature.

The default delegation lifetime is 3600 seconds and is configurable through `WORKER_DELEGATION_TTL_SECONDS`. Delegations are not refreshed or silently extended. Expired, missing, malformed, tampered, or out-of-scope delegations fail closed.

## Permission semantics

Delegation narrows organization and Agent scope to the run even when the initiating API token had wildcard scopes. The permission list is not expanded. Tool invocation requires the delegated principal to hold `tool.invoke`, and the Agent must independently retain an enabled Tool Grant. High-risk Tool approvals remain a separate control.

The worker binds the verified principal to the request actor context while executing the run or Tool Call. Tool execution audit records therefore identify the delegated human/service principal rather than a generic Tool Worker label.

## Cancellation and revocation

An authorized principal with `execution.manage` can revoke a run delegation through:

`POST /api/v1/organizations/{organization_id}/tasks/{task_id}/execution-runs/{run_id}/delegation/revoke`

The request carries a required reason. Revocation is persisted separately from the signed envelope, attributed to the acting principal, and recorded in the Agent Run event stream and audit log. Repeating the operation is idempotent.

For queued, retry-waiting, and approval-waiting runs, revocation transitions the run to `cancelled` immediately. For a running Agent provider turn, revocation sets the cancellation request and the worker discards the provider response when it returns; it cannot retract a request already accepted by the external provider. Tool execution locks the parent run row across its authorization check and side-effect operation. This serializes revocation against the Tool side-effect boundary: if the Tool acquired the lock first, the operation may finish before revocation commits; if revocation commits first, the Tool is denied.

Tool claim and execution re-check the parent delegation. Parent resumption and confirmed-not-executed recovery replay are blocked after revocation. A completed Tool's external side effect cannot be undone by revocation.

This is per-run delegation revocation, not global user/session revocation.

## Legacy records

The new delegation columns are nullable to permit a safe schema migration. Existing queued or retryable Agent Runs without a valid delegation are not executed: claim-time verification marks them failed with `worker_delegation_invalid`. Operators must create a new run under an authenticated principal.

## Security boundary and remaining work

This is a signed, database-persisted, run-scoped delegation for the current trusted API/worker deployment. It is not a general-purpose OAuth token exchange and does not, by itself, establish production readiness.

On merged mainline:
- Signed run-scoped delegation is verified at Agent and Tool execution boundaries.
- Per-run revocation is persisted, attributed, audited, and blocks queued execution and the current recovery replay path.
- An already accepted external provider request cannot be reliably interrupted; its result is discarded when it returns.
- A completed external side effect cannot be undone by revocation.

Still open on mainline:
- Global subject/session/token revocation and live identity-provider revocation checks.
- Full resource-level authorization coverage and deterministic negative testing across every cross-tenant resource path.
- Per-invocation Sandbox identity isolation and complete recovery authorization closure.

These items are being advanced in [Draft PR #23](https://github.com/ZXQ1227/orgos/pull/23), which is not merged into main. The Python sandbox remains experimental and is not a hardened hostile multi-tenant isolation boundary. Production deployment remains blocked by the non-local deployment guard.
