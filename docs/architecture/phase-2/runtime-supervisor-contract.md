# Runtime Supervisor Contract

Status: Proposed for Phase 2 implementation.

## Responsibilities

The Supervisor is a user-scoped local control-plane process. It owns Runtime lifecycle, desired state, backend selection, operation serialization, local health aggregation, recovery decisions, and diagnostic collection.

It does not:
- replace API authentication or tenant authorization;
- grant Agents new permissions;
- execute Agent tools itself;
- expose a public network API;
- own business data schemas;
- silently delete user data.

## State model

Runtime state is derived from desired state plus observed backend state.

Desired state:
- `stopped`
- `running`

Observed state:
- `not_installed`
- `stopped`
- `starting`
- `healthy`
- `degraded`
- `stopping`
- `failed`
- `upgrading`
- `recovering`
- `maintenance_required`

The Supervisor must persist state transitions and operation IDs. A status response must include desired state, observed state, runtime release, backend, last successful readiness timestamp, and the most recent actionable error.

## IPC

Transport: Unix Domain Socket on macOS, stored in a user-only directory with restrictive permissions.

Authentication/authorization:
- Verify socket ownership and permissions.
- Validate peer UID/audit token where available.
- Bind the endpoint to the logged-in user session.
- Do not treat possession of a socket path as sufficient authorization.
- Do not pass a reusable Supervisor secret into the WebView.
- All requests include protocol version, request ID, and deadline.
- Mutating operations require explicit authorization by the local desktop/user context.

The IPC protocol is versioned independently from the Desktop app.

## Operation semantics

Every mutation:
- has a unique operation ID;
- is serialized per Runtime;
- is safe to retry or returns the prior operation result;
- has a deadline and cancellation policy;
- writes a structured event with secret redaction;
- re-observes backend state before deciding whether a retry is safe.

A timeout does not imply failure. The client must query operation status before resubmitting a mutation.

## Operations

| Operation | Semantics |
|---|---|
| GetStatus | Read desired/observed state and component health |
| GetCapabilities | Return supported backend operations and platform features |
| Install | Stage runtime artifacts; no user data deletion |
| Start | Persist desired=running, start backend, await readiness |
| Stop | Persist desired=stopped, stop services gracefully, verify stopped |
| Restart | Keep desired=running, perform bounded stop/start |
| GetLogs | Return bounded, redacted diagnostic output |
| Upgrade | Backup, stage, migrate, validate, activate or recover |
| Backup | Produce and verify a consistent backup |
| Restore | Require explicit target and confirmation; preserve pre-restore backup |
| Uninstall | Remove runtime binaries; preserve data unless separately confirmed |

## Health model

Health must be component-specific:
- Supervisor process
- Backend/VM
- PostgreSQL
- API readiness
- Web readiness
- Agent Worker
- Tool Worker
- Sandbox
- storage capacity and data-root accessibility

Overall Runtime health:
- healthy: all required components ready;
- degraded: core API remains available but one or more non-core components are impaired;
- failed: required service cannot serve work;
- maintenance_required: automatic restart/upgrade is unsafe.

Readiness must be distinct from process liveness. A running process is not necessarily ready to accept work.

## Lifecycle rules

- Desktop exit is not Runtime Stop.
- Explicit Stop persists desired=stopped.
- Supervisor crash recovery reconciles actual state with persisted desired state.
- If a service crashes while desired=running, bounded restart with exponential backoff and jitter is permitted.
- Repeated failure enters failed/maintenance_required and surfaces diagnostics; do not loop forever.
- Before a destructive or schema-changing operation, verify a recoverable backup.
