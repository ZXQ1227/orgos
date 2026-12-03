# ADR-0002: Local Runtime Backend Selection

- Status: Proposed
- Date: 2026-12-03
- Phase: 2

## Context

The current application is built around a Linux-oriented Compose topology: PostgreSQL/pgvector, Redis, MinIO, API, Web, Agent Worker, Tool Worker, and a Linux Sandbox. The macOS launcher currently requires Docker Desktop. Phase 2 must remove that user-facing dependency without creating a bespoke container engine or silently changing the database architecture.

## Options

1. Managed Linux VM running a supported container engine and the existing Compose topology.
2. Native macOS service packaging for each service and dependency.
3. Continue requiring Docker Desktop (rejected as the product target; acceptable only as a temporary development backend).

## Decision

Do not lock the production backend before a measured prototype. Managed Linux VM is the leading candidate because it preserves Linux service parity and existing Compose definitions. Native services remain a comparator to quantify footprint and operational complexity.

No implementation may claim "Docker Desktop is no longer required" until clean-machine installation, start, stop, upgrade, backup, restore, and crash recovery pass on the selected backend.

## Consequences

- Runtime Backend interface must be independent of Docker/VM implementation details.
- PostgreSQL/pgvector remains the database baseline.
- VM disk and PostgreSQL data must be persistent and backup-tested.
- The selected VM manager, guest image, container engine, and included components require license and supply-chain review.
- Apple Silicon support must be verified; Intel support must be explicitly tested or excluded.
- Docker Desktop can remain an optional developer tool, not a runtime product dependency.
