# Local Runtime Backend Evaluation

Status: Evaluation plan. No backend has been selected or benchmarked yet.

## Candidates

### A. Managed Linux VM

A Linux VM is managed by OrgOS using Apple's supported virtualization stack or a maintained VM manager. The VM runs the Linux container engine and Compose-compatible service stack. Docker Desktop is not installed or required.

Advantages:
- Reuses the existing Compose topology and Linux container images.
- Keeps Linux-specific services and Sandbox boundaries inside a VM.
- Avoids building a container engine.
- Creates a clear host/guest boundary for the local Runtime.

Costs and risks:
- VM image distribution and updates.
- Larger download and disk footprint.
- Memory overhead and cold-start latency.
- Port forwarding, DNS, suspend/resume, and file sharing.
- VM disk backup, corruption recovery, and migration.
- Apple Silicon vs Intel support differences.
- Licensing and supply-chain review for bundled third-party components.

### B. Native services

The Supervisor manages API/Web/Worker processes directly and separately installs or packages PostgreSQL/pgvector, Redis, MinIO, and Sandbox.

Advantages:
- Potentially lower VM overhead and faster process startup.
- Native macOS service diagnostics and process control.
- No Linux VM image.

Costs and risks:
- Every dependency needs macOS packaging, upgrade, architecture, and recovery support.
- PostgreSQL extensions and Linux-oriented Sandbox behavior need platform-specific treatment.
- More divergent local and server deployment topologies.
- Higher long-term maintenance burden and weaker parity with existing Compose.

## Required prototype matrix

| Dimension | Measurement |
|---|---|
| Install footprint | Download size and installed disk size |
| Cold start | Fresh install to API + Web ready |
| Warm start | Stopped Runtime to ready |
| Idle memory | Total resident memory after 10 minutes |
| CPU | Idle and representative Agent workload |
| Disk I/O | Database and object-store workload |
| Upgrade | Runtime upgrade time and required downtime |
| Recovery | VM/service crash to ready |
| Backup/restore | Consistent backup time and restore verification |
| Suspend/resume | Sleep/wake behavior and in-flight task outcome |
| Architecture | Apple Silicon; Intel only if claimed |
| Operations | Number of user-visible dependencies and support steps |

## Decision rule

Do not select a backend based on theoretical elegance. The selected default must:
1. pass data persistence and crash-recovery tests;
2. preserve the current PostgreSQL/pgvector requirement;
3. run the current service topology without Docker Desktop;
4. meet an agreed cold-start, idle-memory, and disk-footprint budget;
5. have a maintainable update and security-patching path;
6. have a clean uninstall path that preserves data by default.

Until measurements are recorded, Managed Linux VM is the leading candidate, not an accepted implementation decision.
