# ADR-0001: Runtime Supervisor and Desired State

- Status: Proposed
- Date: 2026-12-03
- Phase: 2

## Context

The current launcher owns Docker Compose commands. Desktop process lifetime and Runtime lifecycle are coupled at the orchestration layer. A Desktop crash or upgrade must not terminate long-running Agent work, and explicit user Stop must not be undone by automatic restart behavior.

## Decision

Introduce a user-scoped OrgOS Runtime Supervisor, independent of the Desktop process. It owns a persisted desired state (`running` or `stopped`) and reconciles observed backend state. Desktop communicates with it through authenticated local IPC. Closing the Desktop does not stop Runtime. Explicit Stop persists `stopped`.

The Supervisor is a lifecycle control plane only; application API authorization and Agent governance remain in the application services.

## Consequences

Positive:
- Desktop and Runtime lifetimes are independent.
- Crash recovery and diagnostics have one owner.
- Backend implementations can evolve without changing Desktop UX.

Costs:
- A separately installed and upgraded background process is required.
- IPC security, state reconciliation, and interrupted-operation semantics must be tested.
- LaunchAgent behavior must not override explicit user Stop.
