# Desktop and Server Architecture Boundaries

Status: **Proposed normative boundary**

## 1. Product surfaces

### OrgOS Desktop
- Native application shell and embedded Workspace.
- Organization selection and Runtime connection UX.
- Local Runtime supervision and diagnostics.
- Device registration and secure credential storage.
- Local update orchestration and user-facing recovery guidance.

Desktop is not the source of truth for identity, authorization, execution state, or audit evidence. A compromised client must not bypass server-side controls.

### OrgOS Server
- Organization and membership authority.
- API Gateway and remote connection endpoint.
- Runtime registration and binding authority.
- Scheduling, Agent/Tool workers, approvals, governance, and audit.
- Persistent state, object storage, backups, and operational observability.
- Server-side authorization and revocation enforcement.

### Workspace
The existing Next.js Workspace remains a client presentation layer. It consumes versioned APIs and must not hold privileged provider credentials or make authorization decisions.

## 2. macOS first

The current repository already has a Swift launcher and a DMG packaging script. Phase 0 retains SwiftUI + WKWebView as the macOS-first shell rather than mandating an immediate Tauri rewrite.

The target Desktop modules are:
- App Shell;
- Workspace WebView;
- Connection Manager;
- Identity / Session Manager;
- Local Runtime Supervisor;
- Keychain integration;
- Update Manager;
- Diagnostics.

## 3. Local Runtime backend decision

For the first macOS productized Local Runtime, use an OrgOS-managed lightweight Linux VM based on Apple's Virtualization.framework, with the existing containerized services running inside the VM. OrgOS manages the VM lifecycle and runtime payload; the user does not install or operate Docker Desktop.

Rationale:
- preserves PostgreSQL/pgvector and the current service topology;
- avoids reimplementing a container runtime;
- provides a clearer host/guest boundary for execution services;
- keeps Docker/Compose concepts behind the Runtime abstraction.

The VM is an implementation backend, not a user-facing Docker product. The host must not expose the Docker socket to Workspace or untrusted tools. VM image update, disk persistence, resource limits, signing, recovery, and deletion semantics require Phase 2 engineering validation.

Native service packaging is not selected for v1 because it would require separately maintaining PostgreSQL, Redis, object storage, worker processes, and Sandbox dependencies on each host OS.

## 4. Remote Server

The first self-hosted Server deployment targets Linux and uses Docker Engine + Docker Compose. It exposes only the HTTPS/WSS gateway through a reverse proxy. Database, queue, object storage administration, worker control, and Sandbox interfaces remain on private networks.

## 5. Lifecycle boundary

- Desktop closing must not stop a Remote Runtime.
- Local Runtime behavior on Desktop exit is governed by explicit user setting; default is keep-running while the user session remains active.
- OS logout/reboot follows graceful stop or configured restart policy.
- Runtime Manager must detect crash, report health accurately, and recover without creating duplicate workers or executions.
- Uninstalling Desktop does not silently delete organization data. Data deletion is a separate explicit action.

## 6. Platform roadmap

macOS is first. Windows later reuses the Runtime Contract and Workspace API but may use a different native supervisor and virtualization backend. Do not promise backend parity until tested.
