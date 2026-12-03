# P2.1 — Runtime Supervisor Skeleton

Status: P2.1.1 recovery and native IPC client implementation added; latest GitHub Actions verification is running.

## P2.1 baseline

- Swift Package products: existing `OrgOSLauncher`, `OrgOSSupervisorCore` library, and `orgos-runtime-supervisor` executable.
- Versioned JSON request/response envelope (protocol v1).
- Persistent JSON state store with atomic writes and restrictive permissions.
- Runtime state and operation journal models.
- Actor-isolated service for status/capabilities/start/stop/restart/operation lookup.
- Operation ID requirement, duplicate-operation lookup, bounded journal, and per-Runtime mutation serialization.
- Unix Domain Socket server with newline-delimited JSON framing, 64 KiB request cap, same-UID peer verification, and mode 0600 socket.
- User LaunchAgent install/uninstall scripts. Uninstall preserves Runtime data.
- macOS CI builds/tests Supervisor and packages helper binary into the DMG.

## P2.1.1 additions

- Supervisor invokes startup reconciliation before opening the IPC socket.
- Startup marks previously running operations as `interrupted` with a terminal timestamp and diagnostic.
- Startup inspects actual backend state and reconciles it with persisted desired state:
  - desired running + actual stopped/not-installed: attempt start, then require healthy;
  - desired stopped + actual active/transitional: attempt stop, then require stopped/not-installed;
  - ambiguous states become degraded rather than being forcefully killed.
- RuntimeBackend start/stop contract now accepts an absolute deadline.
- Mutating requests use a caller deadline or a bounded 120-second default, check deadline before/after backend calls, and record failure rather than claiming success.
- Native Swift `SupervisorIPCClient` supports newline-framed JSON, bounded response size, socket read/write timeouts, partial writes, response request-ID matching, and typed errors.
- Unit tests cover expired deadline rejection, desired-running reconciliation, desired-stopped reconciliation, and interrupted operation recovery.

## Deliberate limitations

- No production Runtime backend is connected. Start/Stop returns an explicit not-configured failure. It never claims that Runtime started.
- Backend implementations must actively enforce the supplied deadline. The Supervisor's post-call check cannot forcibly interrupt a non-cooperative backend.
- The IPC client is a native library primitive; it is not yet wired into the existing Launcher UI or lifecycle.
- The synchronous IPC client must be called off the AppKit main thread.
- IPC is request/response only; no streaming event channel or push notifications.
- Socket peer authentication verifies the macOS UID. It does not yet implement per-process code-signing identity.
- LaunchAgent installation and explicit-stop/KeepAlive behavior still need real macOS lifecycle E2E verification.
- Desired-state reconciliation currently treats ambiguous backend states conservatively; richer repair workflows require backend-specific semantics.
- This is not a production-ready Runtime Supervisor until CI is green and real macOS lifecycle/IPC tests pass.

## Build and test

From repository root:

```bash
cd desktop/macos
swift test
swift build -c release
```

Install the built executable:

```bash
../../scripts/install-runtime-supervisor.sh .build/release/orgos-runtime-supervisor
```

Uninstalling the Supervisor removes its LaunchAgent and executable but deliberately preserves Runtime data and logs.

## Security notes

- The socket lives below `~/Library/Application Support/OrgOS/run`, with parent directories mode 0700 and socket mode 0600.
- Peer UID is checked using `getpeereid`.
- The WebView must never connect to this socket directly. Only the native Desktop process may use the IPC client.
- The Supervisor does not bind TCP.
- The default backend is explicitly unconfigured; do not infer runtime isolation from the Supervisor process boundary.
