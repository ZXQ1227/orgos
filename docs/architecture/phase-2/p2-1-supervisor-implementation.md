# P2.1 — Runtime Supervisor

Status: P2.1.2 implementation added. Latest macOS CI run is pending; do not mark lifecycle E2E verified until the run is green.

## P2.1.1 baseline

- Swift Package products: existing `OrgOSLauncher`, `OrgOSSupervisorCore` library, and `orgos-runtime-supervisor` executable.
- Versioned JSON request/response envelope (protocol v1).
- Persistent JSON state store with atomic writes and restrictive permissions.
- Runtime state and operation journal.
- Actor-isolated service for status/capabilities/start/stop/restart/operation lookup.
- Operation ID requirement, duplicate-operation lookup, bounded journal, and per-Runtime mutation serialization.
- Unix Domain Socket transport with newline-delimited JSON framing, 64 KiB request cap, same-UID peer verification, and mode 0600 socket.
- Startup reconciliation and interrupted-operation recovery.
- Backend start/stop contract accepts absolute deadlines; caller deadline or bounded default.
- Native Swift IPC client supports bounded response, socket timeouts, partial writes, request-ID matching and typed errors.

## P2.1.2 additions

### Native Launcher integration

- Launcher target now links `OrgOSSupervisorCore`.
- `SupervisorLifecycleManager` installs the bundled helper into the per-user Application Support directory and registers a user LaunchAgent.
- Launcher queries Supervisor status over the real Unix socket on a background task and displays Supervisor state in the native header.
- The manager never terminates Supervisor when the Launcher window closes.
- Explicit Supervisor stop/uninstall are separate methods; uninstall removes only the LaunchAgent and helper, preserving Runtime state and logs.
- Helper replacement is staged atomically; changed binaries trigger a launchd restart. IPC readiness uses bounded retry.

### Supervisor process and socket lifecycle

- The executable uses the shared `SupervisorSocketServer` implementation from the Core library.
- The process remains alive independently of the Desktop app; launchd owns crash restart.
- Socket server has same-UID peer validation, bounded newline framing, receive/send timeouts, restrictive socket permissions, and explicit stop cleanup.
- Isolated socket/state paths can be supplied for lifecycle tests.

### Integration tests

- Real UDS request/response round-trip through the production server and IPC client.
- Malformed frame is rejected and the server remains available for a subsequent valid request.
- macOS CI invokes a LaunchAgent lifecycle script that bootstraps an isolated service, kills it to simulate a crash, verifies a new PID/socket, then explicitly unloads the job and verifies KeepAlive does not relaunch it.
- Shell syntax checks run for install, uninstall, and lifecycle scripts.

## Important boundaries and limitations

- **Runtime Start/Stop remains on the existing Compose backend path.** The Supervisor's default backend is still explicitly unconfigured. Launcher status now uses IPC, but Runtime mutations must not be routed to Supervisor until a real backend is connected and verified.
- The lifecycle script verifies LaunchAgent crash restart and explicit unload on a macOS CI runner. It does not prove a user's interactive Desktop quit flow by itself; that guarantee comes from the process separation and must be manually smoke-tested in a signed/notarized app session.
- The synchronous IPC client is called off the main thread.
- Peer authentication verifies UID, not per-process code-signing identity.
- No streaming events/push notifications yet.
- A backend must enforce deadlines cooperatively; a post-call check cannot forcibly interrupt a non-cooperative backend.
- The current backend is not production-ready and does not remove the Docker Desktop dependency from the existing Launcher path.

## Build and test

```bash
cd desktop/macos
swift test
swift build -c release --arch arm64
```

LaunchAgent lifecycle E2E:

```bash
scripts/test-supervisor-launchagent.sh desktop/macos/.build/arm64-apple-macosx/release/orgos-runtime-supervisor
```

## Security notes

- Socket path is under `~/Library/Application Support/OrgOS/run`; parent directories are mode 0700 and socket mode 0600.
- Peer UID is checked using `getpeereid`.
- The WebView must never connect to the Supervisor socket. Only the native Desktop process may use the IPC client.
- The Supervisor does not bind TCP.
- Runtime data and logs are preserved by Supervisor uninstall.
