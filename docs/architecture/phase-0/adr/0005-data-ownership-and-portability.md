# ADR-0005: Data Ownership and Runtime Portability

Status: Accepted (Phase 0 architecture freeze, 2026-12-02)  
Date: 2026-12-02

## Context
Hybrid operation requires local and remote execution while preventing accidental replication, secret leakage, duplicate execution, and inconsistent state.

## Decision
PostgreSQL remains authoritative for transactional state. Organization ownership is distinct from physical Runtime placement. Every object has an explicit ownership scope. No implicit cross-runtime synchronization is allowed. Asset publishing and data export/import use explicit manifests, authorization, versioning, integrity checks, secret redaction, and audit. Live execution state requires safe handoff, never raw copying.

## Consequences
- Runtime-local operational state is not transparently shared.
- Agent/Skill definitions can be published as versioned assets.
- Memory/data export requires explicit selection and authorization.
- Active task migration is a later protocol with fencing and idempotency guarantees.

## Relations and constraints

- **Constrained by ADR-0001**: Ownership scope is Organization ownership, distinct from physical Runtime placement.
- **Constrained by ADR-0002**: No implicit cross-runtime synchronization; only explicit binding-aware transfer is permitted.
- **Constrained by ADR-0006**: Asset publishing, export and import are authorization-gated, audited, and subject to secret redaction.
- **Constrained by ADR-0007**: Transfer manifests and asset package formats are independently versioned; integrity checks are mandatory.

## Alternatives considered
- Replicate all Organization data automatically: rejected due to conflict, privacy, and authority ambiguity.
- Treat each Runtime as a separate Organization: rejected because it breaks the Organization-centric product model.
