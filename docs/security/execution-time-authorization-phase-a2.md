# Phase A.2: Execution-Time Authorization and Delegation Revocation

## Scope

Phase A.2 adds durable, per-Agent-Run delegation revocation and enforces it at the Agent Worker, Tool Worker, and current Tool Recovery replay boundaries. It builds on the signed delegation envelope introduced in Phase A.1; it does not replace the API token issuer or add global identity-provider session revocation.

## Revocation API

`POST /api/v1/organizations/{organization_id}/tasks/{task_id}/execution-runs/{run_id}/delegation/revoke`

- Requires a verified API bearer principal, organization scope, Agent scope, and `execution.manage`.
- Requires a human-readable reason.
- Is idempotent for an already-revoked run.
- Persists `delegation_revoked_at`, `delegation_revoked_by`, and `delegation_revocation_reason` separately from the signed delegation payload.
- Appends a run event and an organization audit event.
- Cancels queued, retry-waiting, and approval-waiting runs immediately.
- For a running Agent provider turn, sets the cancellation request; the worker discards the response after the provider returns.

## Execution checks

1. Agent Run claim rejects revoked/cancel-requested runs.
2. Agent execution re-verifies the delegation and re-checks the delegated `org.write` permission after acquiring the run row lock and before provider invocation.
3. After the provider returns, the worker reloads and re-checks revocation before persisting the provider result or creating Tool Calls.
4. Tool claim verifies the parent Run delegation and cancels calls whose parent delegation is revoked.
5. Tool execution locks the parent Run row, verifies its delegation, and re-checks delegated `tool.invoke` permission before invoking the executor.
6. Parent Run resumption, manual retry, and confirmed-not-executed recovery replay refuse to requeue work after revocation.
7. Tool creation checks that the parent Run has not been revoked.

## Concurrency and side-effect semantics

The Tool executor holds a row lock on the parent Agent Run from its final authorization check through the side-effect operation and result commit. Revocation uses the same row lock. This establishes a clear ordering:

- If revocation commits first, the Tool is denied.
- If the Tool obtains the lock first, its already-started operation may finish before revocation commits.

The Agent provider turn is considered authorized when the worker commits its `provider.started` event after the final delegation and permission check. Revocation committed before that point prevents the turn from starting; revocation committed afterward cannot reliably interrupt the already-authorized provider request. Its result is discarded when control returns to OrgOS. Revocation cannot undo an external side effect that has already completed.

## Audit and data model

Alembic revision `0018_delegation_revoke` (file `0018_worker_delegation_revocation.py`) adds three nullable fields to `agent_runs`. Existing rows are not implicitly marked revoked. The original signed payload and signature are not modified; this preserves signature verification and provides an auditable revocation record.

## Negative verification

The Phase A.2 tests cover:

- Signature verification fails closed when the persisted run is revoked.
- The revocation endpoint requires the `execution.manage` permission through the central API authorization mapping; missing permission is denied.
- An authenticated principal can revoke a queued run in its authorized organization/Agent scope.
- A revoked queued run transitions to `cancelled`, records the revoking principal, and is not claimable by an Agent Worker.
- A revoked run cannot be manually retried with its invalidated delegation.

## Explicit non-goals and remaining risks

- No global subject/session/token revocation list or live IdP introspection is added.
- An in-flight provider request cannot be interrupted reliably by this application-level revocation.
- A Tool side effect that acquired the parent Run lock before revocation may complete.
- Completed side effects cannot be undone.
- Sandbox tenant isolation remains experimental; no hostile-code security boundary is claimed.
- Recovery operator authorization still depends on the existing recovery API's permission and evidence controls; this phase specifically blocks replay/requeue after the parent Run is revoked.
- The non-local deployment guard must remain until the remaining production security requirements are independently verified.
