# P2.2 — Runtime Backend Ownership Transfer

Status: implementation in progress; macOS CI and real-machine validation pending.

## Objective

Transfer all Runtime lifecycle mutations to the long-lived Runtime Supervisor. The Launcher is a UI/IPC client, not a second lifecycle controller.

## Implemented in this branch

### Supervisor-owned Compose adapter

- Added `ComposeRuntimeBackend` to `OrgOSSupervisorCore`.
- Uses an injectable command runner; the production runner invokes the Docker CLI directly with argument arrays and no shell.
- Child output is redirected to temporary files to avoid pipe back-pressure deadlocks.
- Runtime commands have absolute deadlines. A timed-out process is terminated and escalated to SIGKILL.
- `inspect` and `health` parse Compose JSON output and aggregate required service state.
- Start uses `compose up -d --wait`; stop uses bounded `compose stop`.
- The Compose project name remains `orgos` to preserve the existing Compose project identity and named volumes.
- Required service list mirrors the current Compose application services, not one-off init containers.

### Secret handling

- Added `KeychainRuntimeSecretProvider`, using the same Keychain service/account names as the existing macOS Launcher.
- The Supervisor reads secrets on demand and passes them only to the Docker CLI child process environment.
- Secrets are not written into the LaunchAgent plist, Compose env file, command-line arguments, or WebView.
- **Unverified release gate:** Keychain ACL behavior for the separately launched Supervisor helper must be validated with the actual signed/notarized distribution. An ad-hoc CI build does not prove that the helper can read the Launcher's Keychain items without a user prompt. If required, use a deliberate shared signing/access-group design rather than weakening Keychain protection.

### LaunchAgent configuration

- LaunchAgent receives only non-secret runtime directory and env-file paths.
- If the helper binary or LaunchAgent plist changes, the manager unloads and bootstraps the job so launchd reads the new executable arguments/environment.
- A simple kickstart is not sufficient to refresh changed plist environment values.

### Launcher ownership

- Launcher Start/Stop now call `SupervisorLifecycleManager.perform` over the real UDS IPC.
- Each mutation carries a unique operation ID and a bounded deadline.
- Launcher status is refreshed from Supervisor state after the operation.
- Launcher no longer calls its legacy Compose backend's Start/Stop methods.
- Existing direct Compose availability/log methods remain transitional read-only/diagnostic paths and should be removed or routed through Supervisor before declaring full ownership transfer.

### IPC operation duration

- Lifecycle mutations can take longer than the previous 10-second socket write timeout.
- Server response timeout is extended to 240 seconds for Start/Stop/Restart, while request reads remain bounded.
- Client timeout is bounded at 240 seconds; request deadline is 210 seconds.

## Important implementation constraints

- This backend is a temporary development backend and still requires Docker CLI + a running Docker daemon, normally Docker Desktop on macOS.
- It does not satisfy the final no-Docker Desktop user experience.
- Do not change PostgreSQL + pgvector, existing data volumes, or Compose project identity in this phase.
- Do not claim production-ready Sandbox isolation from Docker Compose limits alone.
- Runtime Start/Stop operations are serialized and journaled by Supervisor; Launcher does not mutate Runtime state directly.
- A successful Docker CLI command is not sufficient: Supervisor verifies observed health/stopped state before reporting success.

## Validation

Automated tests cover:
- Required service health aggregation.
- Missing service -> degraded state.
- Start/stop commands and bounded CLI arguments.
- Missing Compose manifest.
- Supervisor delegates Start/Stop to the injected backend and persists operation outcomes.
- Existing UDS and Supervisor lifecycle tests remain part of macOS CI.

Still required:
1. Green full macOS CI, including LaunchAgent crash-restart E2E and DMG packaging.
2. Test with Docker Desktop running and not running.
3. Test first start with empty volumes and subsequent start with existing data.
4. Verify Start/Stop idempotency and concurrent requests through real UDS.
5. Verify Keychain access from launchd-launched helper in a signed app session.
6. Verify Launcher quit/reopen does not interrupt Runtime.
7. Verify Docker daemon unavailable / helper unavailable / missing Compose manifest error states.
8. Verify logs and diagnostics do not leak credentials.

## Next decision: Managed VM prototype

P2.2 does not select the final local backend. The next comparison must prototype a managed Linux VM backend against the same `RuntimeBackend` contract and measure:
- Download size and installed disk footprint.
- Cold boot and warm boot time.
- CPU/RAM idle and under load.
- PostgreSQL/pgvector persistence and backup/restore.
- Sandbox boundary and host filesystem/network isolation.
- Upgrade/rollback and crash recovery.
- Apple Silicon support and any Intel support commitment.
- License, image provenance, update and vulnerability response.

No production backend decision until measurements and clean-machine tests are recorded in ADR-0002.
