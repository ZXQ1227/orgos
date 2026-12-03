# P2.1 — Runtime Supervisor Skeleton

Status: implementation skeleton added; macOS build and runtime verification pending.

## Added

- Swift Package products: `OrgOSSupervisorCore` library and `orgos-runtime-supervisor` executable.
- Versioned JSON request/response envelope (protocol v1).
- Persistent JSON state store with atomic writes and restrictive permissions.
- Runtime state and operation journal models.
- Actor-isolated service for status/capabilities/start/stop/restart/operation lookup.
- Operation ID requirement, duplicate-operation lookup, bounded journal, and per-Runtime mutation serialization.
- Unix Domain Socket server with 64 KiB request cap, same-UID peer verification, and mode 0600 socket.
- User LaunchAgent install/uninstall scripts. Uninstall preserves data.
- Unit tests for protocol rejection, operation ID requirement, backend failure recording, and truthful unconfigured status.

## Deliberate limitations

- No production backend is connected. Start/Stop returns an explicit not-configured failure. It never claims that Runtime started.
- Desired-state reconciliation after Supervisor restart is not yet implemented; this is the next P2.1 increment.
- Operation deadlines are checked at request admission. Backend cancellation/deadline propagation is not yet implemented.
- Socket server currently handles one bounded JSON request per connection and has no streaming event channel.
- Socket peer authentication verifies the macOS UID. It does not yet implement per-process code-signing identity.
- LaunchAgent install script requires a built executable path. Packaging it into the Desktop DMG is not yet wired.
- This skeleton is not a production-ready Runtime Supervisor until the macOS CI build and IPC integration tests pass.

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
- The WebView must never connect to this socket directly. Only the native Desktop IPC client may do so.
- The Supervisor does not bind TCP.
- The default backend is explicitly unconfigured; do not infer runtime isolation from the Supervisor process boundary.
