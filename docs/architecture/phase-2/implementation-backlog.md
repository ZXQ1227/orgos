# Phase 2 Implementation Backlog

This backlog is ordered to reduce architectural risk. Items remain open until verified by CI or a reproducible macOS test.

## P2.0 — Contracts and baseline

- [ ] Define Runtime state machine and transition table.
- [ ] Define Supervisor IPC request/response/error envelope and protocol version.
- [ ] Define operation journal and idempotency behavior.
- [ ] Capture current Compose service dependencies, persistent volumes, ports, secrets, and readiness endpoints.
- [ ] Define performance budgets and test machine profile.

## P2.1 — Supervisor skeleton

- [ ] Add a separately executable Runtime Supervisor target.
- [ ] Add LaunchAgent install/uninstall and user-session lifecycle.
- [ ] Add authenticated local IPC; verify peer UID/audit identity and socket permissions.
- [ ] Add persisted desired state and operation journal.
- [ ] Serialize mutating operations per Runtime.
- [ ] Add status, capabilities, bounded logs, and diagnostics endpoints.
- [ ] Prove Desktop process termination does not terminate Supervisor.

## P2.2 — Backend prototypes

- [ ] Define RuntimeBackend protocol and conformance tests.
- [ ] Implement a development Compose backend adapter for current local development.
- [ ] Prototype Managed Linux VM backend on Apple Silicon.
- [ ] Prototype Native service packaging comparator.
- [ ] Record install size, cold/warm start, idle memory, upgrade and recovery measurements.
- [ ] Select production local backend through a separate Accepted ADR.

## P2.3 — Persistent data and health

- [ ] Introduce stable Runtime data root and per-Runtime IDs.
- [ ] Separate liveness from readiness for every required service.
- [ ] Add storage capacity and data-root health.
- [ ] Implement consistent PostgreSQL/object-store backup and verified restore.
- [ ] Verify data survives app replacement and host reboot.

## P2.4 — Recovery

- [ ] Supervisor crash and restart.
- [ ] Backend/VM crash.
- [ ] Individual API/Web/Worker/DB service crash.
- [ ] Host sleep/wake and login.
- [ ] Interrupted Start/Stop/Upgrade operations.
- [ ] Explicit Stop remains stopped after Supervisor restart.
- [ ] Bounded retry with backoff and maintenance-required terminal state.

## P2.5 — Version manager

- [ ] Define signed/verified Runtime release manifest.
- [ ] Define Desktop ↔ Supervisor protocol compatibility.
- [ ] Define Runtime ↔ backend and Runtime ↔ DB schema compatibility.
- [ ] Stage upgrades and verify backup before migration.
- [ ] Validate health before activation.
- [ ] Define safe rollback vs maintenance recovery behavior.

## P2.6 — Desktop integration

- [ ] Replace direct Compose calls with Supervisor IPC client.
- [ ] Display Supervisor and per-component health.
- [ ] Display operation progress and recoverable failure actions.
- [ ] Preserve Runtime operation when Desktop closes or updates.

## P2.7 — Distribution gate

- [ ] Clean macOS install with no Docker Desktop installed.
- [ ] Start, stop, restart, upgrade, backup and restore.
- [ ] Uninstall while preserving data.
- [ ] Verify app replacement and host reboot recovery.
- [ ] CI builds/tests Supervisor and backend conformance suite.
- [ ] Publish supported hardware/macOS matrix and measured resource profile.
