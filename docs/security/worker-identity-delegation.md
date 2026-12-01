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

The payload is immutable for the lifetime of the run. The signature is checked against the run's actual ID, organization ID, and Agent ID before the execution worker claims a run, before execution begins, before the Tool Worker claims a Tool Call, and again immediately before Tool execution.

The default delegation lifetime is 3600 seconds and is configurable through `WORKER_DELEGATION_TTL_SECONDS`. Delegations are not refreshed or silently extended. Expired, missing, malformed, tampered, or out-of-scope delegations fail closed.

## Permission semantics

Delegation narrows organization and Agent scope to the run even when the initiating API token had wildcard scopes. The permission list is not expanded. Tool invocation requires the delegated principal to hold `tool.invoke`, and the Agent must independently retain an enabled Tool Grant. High-risk Tool approvals remain a separate control.

The worker binds the verified principal to the request actor context while executing the run or Tool Call. Tool execution audit records therefore identify the delegated human/service principal rather than a generic Tool Worker label.

## Cancellation and recovery

A cancelled run cannot be claimed or invoke new Tools. Tool execution checks the parent run state and current Tool Grant again before performing work. Recovery workers do not receive a new identity or replay permission; replay remains governed by the existing recovery controls and the parent run's delegation.

## Legacy records

The new delegation columns are nullable to permit a safe schema migration. Existing queued or retryable Agent Runs without a valid delegation are not executed: claim-time verification marks them failed with `worker_delegation_invalid`. Operators must create a new run under an authenticated principal.

## Security boundary and remaining work

This is a signed, database-persisted, run-scoped delegation for the current trusted API/worker deployment. It is not a general-purpose OAuth token exchange, does not provide live identity-provider revocation/introspection, and does not make the current Sandbox a hostile multi-tenant isolation boundary.

Phase A.2 must add explicit execution-time authorization/revocation policy, delegated identity handling for all recovery operator/replay paths, and end-to-end negative tests for cancellation races, expired delegation during long-running work, and cross-tenant/resource attempts. Production deployment remains blocked by the existing non-local deployment guard.
