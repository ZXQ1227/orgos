# Phase 0 — Architecture Freeze

Status: **Proposed baseline for owner review**  
Scope: architecture contracts and documentation only  
Implementation status: **No runtime, schema, API, or UI code changed by Phase 0**

## Purpose

Freeze the architectural constraints that subsequent productization phases must implement. This document is normative for new work once accepted. It does not claim that planned capabilities already exist.

## Product decision baseline

- Product: self-hosted Agent Operating System.
- Organization is the tenant, ownership, and governance boundary.
- A human identity is distinct from organization membership.
- Desktop is a client and local-runtime supervisor, never the authorization authority.
- Local and remote deployments implement one versioned Runtime Contract.
- Team Server is self-hosted on Linux.
- macOS is the first desktop platform.
- PostgreSQL remains the authoritative transactional store for the current product line.
- Cross-runtime transfer is explicit, versioned, authorized, and auditable.

## Decision register

| ADR | Decision | Status |
|---|---|---|
| [0001](adr/0001-organization-centric-identity.md) | Organization tenancy and identity model | Proposed |
| [0002](adr/0002-runtime-contract-and-topology.md) | Runtime identity, topology, and contract | Proposed |
| [0003](adr/0003-local-runtime-backend.md) | Managed Linux VM for macOS Local Runtime | Proposed |
| [0004](adr/0004-desktop-server-boundary.md) | Desktop / Server responsibility boundary | Proposed |
| [0005](adr/0005-data-ownership-and-portability.md) | Data ownership, persistence, and portability | Proposed |
| [0006](adr/0006-security-trust-boundaries.md) | Security and execution trust boundaries | Proposed |
| [0007](adr/0007-versioning-and-compatibility.md) | Versioning and compatibility policy | Proposed |

“Proposed” means documented for review, not yet accepted as immutable. Product-owner approval changes the status to Accepted. Implementation must not silently override an accepted ADR; changes require a superseding ADR.

## Current implementation baseline

The merged mainline currently contains a FastAPI API, Next.js console, PostgreSQL/Alembic persistence, Redis, MinIO, Agent and Tool workers, a constrained experimental Sandbox, Docker Compose deployment, and a Swift macOS launcher that starts the Compose stack and opens the local workbench.

Current mainline does **not** yet provide the complete target architecture:
- The API validates externally issued signed bearer tokens; it is not yet a complete built-in user identity provider or token issuer.
- Resource-level authorization coverage remains partial.
- Global identity-provider revocation and Sandbox identity isolation remain incomplete on mainline.
- Python Sandbox remains experimental and is not a hostile-code or production multi-tenant boundary.
- The macOS launcher currently requires Docker Desktop.
- Runtime registration, multi-runtime organization bindings, remote Team connections, and cross-runtime portability are target capabilities, not current guarantees.

See [Current System Status](../../engineering/current-system-status.md) for the merged-main evidence baseline.

## Normative domain vocabulary

- **Organization**: tenant and governance boundary; owns business resources.
- **User**: human identity independent of any one organization.
- **Membership**: a user's relationship to an organization, including status and role grants.
- **Runtime**: an independently addressable execution and operational environment.
- **Runtime Binding**: an explicit association between an organization and a runtime, including environment purpose and allowed capabilities.
- **Agent**: an organization-owned definition/identity; execution occurs in a runtime under delegated authority.
- **Execution**: a durable attempt to perform work, owned by one organization and executed by one runtime.
- **Service Principal**: non-human identity used by workers and services.
- **Delegation**: short-lived, scoped authority derived from an authorized actor or policy.

## Freeze rules

1. Organization ID is mandatory on every tenant-owned resource and every tenant-scoped event.
2. Runtime ID identifies where execution occurs; it never replaces Organization ID.
3. No client-supplied tenant, actor, role, permission, or delegation claim is trusted without server-side verification.
4. A Runtime must reject requests outside its registered organization bindings and capabilities.
5. No implicit cross-runtime synchronization of Memory, task state, secrets, credentials, or execution state.
6. Runtime Contract changes are versioned and compatibility-declared.
7. PostgreSQL remains authoritative for transactional business and execution state; caches and object stores are not sources of truth.
8. Security controls must be enforced at the server and execution boundaries, not only in the Desktop UI.
9. Existing behavior and migration impact must be documented before schema or API changes.
10. Implemented, Enforced, Partial, Experimental, and Planned must remain distinct status labels.

## Architecture acceptance checklist

- [ ] All seven ADRs reviewed and accepted by product owner.
- [ ] Runtime Contract defines identity, lifecycle, health, capabilities, execution, events, cancellation, recovery, and version negotiation.
- [ ] Organization and Runtime cardinality and binding semantics are unambiguous.
- [ ] Desktop and Server responsibilities do not overlap in authority.
- [ ] Data ownership and replication rules are explicit.
- [ ] Security trust boundaries cover API, workers, tools, Sandbox, and Recovery.
- [ ] Version compatibility and migration policy are explicit.
- [ ] Existing-mainline gaps are recorded without overstating readiness.
- [ ] No unresolved decision blocks Phase 1 / Phase 2 architecture.

## Deferred to later phases

- Database migrations and identity-provider implementation.
- Runtime Manager, VM provisioning, and service supervision.
- Remote connection implementation and gateway hardening.
- Production Sandbox threat-model validation.
- Desktop UX, installer signing/notarization, and auto-update.
- Organization asset import/export and execution handoff.

These are implementation work items, not reasons to leave the architectural contract ambiguous.
