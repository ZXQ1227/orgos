# ADR-0003: Managed VM Backend for macOS Local Runtime

Status: Accepted (Phase 0 architecture freeze, 2026-12-02)  
Date: 2026-12-02

## Context
The current macOS launcher requires Docker Desktop and runs the existing Compose stack. The target product must not require users to install or operate Docker Desktop, while preserving PostgreSQL/pgvector, worker services, and Sandbox isolation.

## Decision
For the first macOS Local Runtime, use an OrgOS-managed lightweight Linux VM backed by Apple's Virtualization.framework. Run the existing containerized service topology inside the guest. OrgOS owns VM lifecycle, image integrity, persistent disk, resource limits, health, and upgrades. Do not expose the guest Docker socket to the host Workspace or tools.

## Consequences
- Reuses current service/container topology and PostgreSQL.
- Avoids writing a native process/container supervisor for every dependency.
- Adds VM image distribution, provisioning, storage, and recovery work.
- Requires a Phase 2 prototype proving boot time, footprint, data durability, upgrade, backup, and crash recovery.
- Windows will require a separately evaluated virtualization backend.

## Relations and constraints

- **Constrained by ADR-0002**: The VM-hosted service stack implements the single Runtime Contract; local and remote supervisor semantics stay aligned.
- **Constrained by ADR-0004**: OrgOS (the desktop launcher) owns VM lifecycle, provisioning and upgrades; the guest is never user-operated.
- **Constrained by ADR-0006**: The guest Docker socket is not exposed to the host Workspace or tools; the VM is part of the isolation story but does not by itself constitute a hardened hostile-code boundary.
- **Constrained by ADR-0007**: VM image distribution, upgrade and rollback follow the compatibility matrix and backup/recovery requirements.
- **Gate**: Acceptance is conditional on the Phase 2 prototype proving boot time, footprint, data durability, upgrade and crash recovery.

## Alternatives considered
- Native host services: rejected for v1 due to packaging and maintaining PostgreSQL, Redis, object storage, workers, and Sandbox across host platforms.
- Require Docker Desktop: rejected because it violates the consumer installation goal.
- Reimplement a container engine: rejected as excessive security and maintenance scope.
