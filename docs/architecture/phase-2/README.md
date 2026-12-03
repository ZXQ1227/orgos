# Phase 2 — Runtime Independence

Status: **Architecture and implementation plan in progress**  
Branch: `phase-2/runtime-independence`  
Baseline: `main`  
Platform: macOS first  
Scope: local Runtime lifecycle, backend abstraction, persistence, health, crash recovery, and version management.

## 1. Why this phase exists

The current macOS installer packages the OrgOS source tree and a Swift launcher. The launcher still requires Docker Desktop and invokes Docker Compose. This is a launcher-managed Compose stack, not an OrgOS-managed Runtime.

Phase 2 moves lifecycle ownership into a Runtime Supervisor that is independent of the Desktop process. Closing the Desktop must not terminate a running Agent task. The user must not need to install or operate Docker Desktop.

## 2. Phase 2 outcomes

- A user-scoped Runtime Supervisor owns local Runtime lifecycle.
- Desktop communicates with the Supervisor through a local authenticated IPC contract.
- Runtime services can start, stop, restart, report readiness, expose redacted logs, and recover after host/app/process restarts.
- Runtime data lives in a stable OrgOS-owned directory, not inside the app bundle or a temporary Compose project.
- Runtime release versions and database schema versions are tracked independently from Desktop versions.
- Backend implementations are replaceable behind a stable interface.
- A macOS managed-Linux-VM prototype is compared against a native-service prototype before selecting the default distribution backend.

## 3. Current mainline facts

Verified from `main`:

- `scripts/build-macos-app.sh` builds the Swift launcher and copies runtime source into `OrgOS.app/Contents/Resources/OrgOSRuntime`.
- `docker-compose.yml` defines PostgreSQL/pgvector, Redis, MinIO, API, Web, Agent Worker, Tool Worker, and Sandbox services.
- PostgreSQL, Redis, MinIO, and Sandbox state use named Compose volumes.
- API and Web have health checks; Worker services use restart policies, but the overall stack has no OrgOS-owned desired-state supervisor.
- `.github/workflows/ci.yml` already builds the macOS DMG on macOS 15.
- `docs/engineering/current-system-status.md` records the Sandbox as experimental and not a production hostile-code or multi-tenant boundary.

## 4. Target architecture

```text
OrgOS Desktop (SwiftUI)
  ├─ Workspace (WKWebView; Phase 1 deliverable)
  ├─ Connection Client
  └─ Runtime IPC Client
          │ authenticated local IPC
          ▼
OrgOS Runtime Supervisor (user-scoped LaunchAgent)
  ├─ Desired-state controller
  ├─ Runtime registry and version manager
  ├─ Health/readiness monitor
  ├─ Crash recovery and operation journal
  ├─ Diagnostics and secret redaction
  └─ Runtime Backend interface
          │
          ├─ Managed Linux VM backend (candidate)
          │    └─ Linux container engine + Compose + OrgOS services
          └─ Native service backend (prototype / comparator)
               └─ PostgreSQL, Redis, API, Web, Workers, Sandbox
```

The Desktop is a client, not the Runtime owner. The Supervisor is the lifecycle authority. The Runtime backend executes the requested operations. API authorization and Agent governance remain in the application services and are not replaced by the Supervisor.

## 5. Runtime lifecycle contract

Supervisor operations:

- `GetRuntime`, `GetStatus`, `GetCapabilities`
- `Install`, `Start`, `Stop`, `Restart`
- `CheckHealth`, `GetLogs`, `GetDiagnostics`
- `Upgrade`, `Backup`, `Restore`
- `UninstallRuntime` (data-preserving by default)

Every mutating operation must have an operation ID, idempotency behavior, bounded timeout, audit/diagnostic record, and explicit terminal result. Start/stop/upgrade operations must be serialized per Runtime.

Desktop IPC is local-only and authenticated. Prefer Unix Domain Socket with restrictive file permissions and peer-process/user validation. Do not bind the Supervisor control API to a TCP port. The WebView must never receive the Supervisor control credential.

## 6. Desired-state and process lifecycle

- Runtime desired state is persisted as `running` or `stopped`.
- Closing the Desktop does not change desired state and does not stop Runtime.
- Explicit Stop changes desired state to `stopped`; automatic recovery must respect that choice.
- If desired state is `running`, the Supervisor reconciles actual state after crash/reboot/login.
- LaunchAgent KeepAlive may restart the Supervisor, but the Supervisor must reconcile state before starting services.
- Startup-at-login is user-configurable; it is not silently enabled.
- A crashed Desktop must not kill the Supervisor or in-flight Worker tasks.
- The Supervisor must never interpret an uncertain operation as success. It re-checks backend state before retrying.

## 7. Data ownership

Canonical user data root:

`~/Library/Application Support/OrgOS/`

Suggested layout:

- `runtime/registry.json`: Runtime identity, backend, desired state, release version.
- `runtime/current/`: active Runtime release metadata and immutable manifests.
- `data/runtime/<runtime-id>/`: persistent Runtime data and backend disk image.
- `logs/supervisor/`: Supervisor logs.
- `logs/runtime/<runtime-id>/`: Runtime logs.
- `backups/<runtime-id>/`: verified backup artifacts.
- `cache/images/`: disposable image/cache layers only.
- Keychain: desktop/Supervisor secrets and local IPC credential material.

Do not put mutable databases or user data inside `OrgOS.app`, `.build`, a cache directory, or an ephemeral VM filesystem. A managed VM's persistent virtual disk belongs under the stable data root. PostgreSQL must use its own persistent filesystem, not a generic host file-share mount.

## 8. Backend decision strategy

The architecture must not prematurely lock in a VM implementation. Build two bounded prototypes against the same Runtime Backend interface:

**Managed Linux VM candidate**
- Use Apple's Virtualization.framework-backed VM management through a maintained, auditable open-source VM manager or a narrowly scoped native wrapper.
- Run a supported Linux container engine and Compose inside the VM.
- Bundle/manage the runtime so users do not install Docker Desktop.
- Persist the VM disk and runtime state under the OrgOS data root.
- Verify image architecture, networking, DNS, port forwarding, suspend/resume, disk growth, upgrade, backup, and recovery.

**Native service comparator**
- Run API/Web/Workers as user-scoped processes and manage PostgreSQL/Redis/MinIO/Sandbox as separately supervised services.
- Measure packaging, architecture compatibility, service upgrades, process isolation, sandboxing, backup, and support burden.
- Do not replace PostgreSQL with SQLite as a shortcut; the existing application uses PostgreSQL/pgvector and SQLAlchemy.

Select a default only after measuring install size, cold start, idle memory, CPU, upgrade duration, recovery time, and operational complexity on supported Apple Silicon hardware. Intel macOS support must be explicitly tested or excluded.

## 9. Compatibility and upgrade

Version dimensions are separate:

- Desktop app version
- Supervisor protocol version
- Runtime release version
- Backend/VM image version
- API/Web/Worker image or bundle versions
- Database schema version

A release manifest must declare the supported compatibility range and migration steps. Upgrade sequence:

1. Acquire the per-Runtime operation lock.
2. Verify available disk space and backend health.
3. Create and verify a recoverable backup.
4. Stage immutable new Runtime artifacts.
5. Apply schema migration with an explicit compatibility policy.
6. Start the new Runtime and run readiness plus smoke checks.
7. Commit the new active version only after verification.
8. On failure, restore the previous service artifacts and database backup when rollback is safe.

Do not promise binary rollback across an irreversible database migration. A failed migration must enter a recoverable maintenance state, not repeatedly restart against a partially migrated database.

## 10. Phase 2 implementation sequence

1. **P2.0 Contract & instrumentation** — define IPC schema, state machine, operation journal, backend protocol, and baseline measurements.
2. **P2.1 Supervisor skeleton** — user-scoped LaunchAgent, local IPC, status, serialized operations, and structured logs.
3. **P2.2 Backend spike** — managed VM and native-service prototypes; publish measured comparison and recommendation.
4. **P2.3 Persistent data & health** — stable data root, health/readiness aggregation, log collection, and backup/restore proof.
5. **P2.4 Desired-state recovery** — Supervisor restart, host reboot/login, VM crash, service crash, interrupted operation, and explicit-stop tests.
6. **P2.5 Runtime version manager** — manifest, compatibility checks, staged upgrade, migration gate, rollback/recovery.
7. **P2.6 Desktop integration** — replace direct Compose orchestration with Supervisor IPC client after Phase 1 Desktop Foundation is merged and verified.
8. **P2.7 Distribution validation** — clean-machine install/uninstall/upgrade/backup/restore tests and measured resource profile.

## 11. Acceptance criteria

- [ ] Desktop close/relaunch does not stop a running Runtime or lose task progress.
- [ ] Supervisor starts independently and is recoverable after process crash.
- [ ] Explicit Stop persists desired state and is not undone by KeepAlive.
- [ ] Local IPC is not exposed on a network interface and rejects unauthorized callers.
- [ ] API, Web, Worker, database, and Sandbox health are observable separately.
- [ ] Runtime data survives Desktop upgrade, app replacement, VM restart, and host reboot.
- [ ] Uninstall preserves data unless the user explicitly confirms data deletion.
- [ ] Runtime upgrade verifies backup, compatibility, migrations, readiness, and recovery behavior.
- [ ] No mandatory Docker Desktop installation for the selected production local backend.
- [ ] Managed VM vs native prototype results are recorded; backend selection is evidence-based.
- [ ] CI builds and tests Supervisor and backend components on macOS.
- [ ] Sandbox limitations remain explicit; Phase 2 does not claim production hostile-code isolation.

## 12. Dependencies and non-goals

Phase 1 Desktop Foundation remains a prerequisite for final Desktop integration. Phase 2 can develop and test the Supervisor/backend independently, but must not assume the previous unmerged Desktop changes exist on `main`.

Out of scope:
- Built-in Organization Identity Provider and OIDC (Phase 3).
- Self-hosted Linux Server bundle (Phase 4).
- Production Team Runtime and remote multi-device governance (Phase 5).
- Windows client.
- Rewriting the API/Agent domain runtime or database engine.
