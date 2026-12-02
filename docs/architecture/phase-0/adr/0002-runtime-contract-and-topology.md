# ADR-0002: Runtime Contract and Topology

Status: Accepted (Phase 0 architecture freeze, 2026-12-02)  
Date: 2026-12-02

## Context
OrgOS must support local development and self-hosted team execution without forking product logic or conflating Organization with deployment.

## Decision
Define one logical Runtime Contract. Organization-to-Runtime association is many-to-many through an explicit Runtime Binding. A Runtime may host multiple organizations only with complete tenant isolation. Each Execution has one Organization and one Runtime. Local and Remote implement the same contract with different supervisors.

## Consequences
- Runtime ID becomes explicit in execution and operational records.
- Runtime registration, capability negotiation, health, and lifecycle APIs are required.
- Existing single-local-stack assumptions must be migrated incrementally.
- No implicit state synchronization between runtimes.

## Relations and constraints

- **Constrained by ADR-0001**: Every Execution carries exactly one Organization and one Runtime; tenant isolation is a precondition for sharing a Runtime across organizations.
- **Constrained by ADR-0007**: The Runtime Contract is independently versioned; unsupported required contract versions fail closed.
- **Constrains ADR-0003**: The managed-VM local backend is one implementation of this contract and must not diverge from the Remote supervisor semantics.
- **Constrains ADR-0005**: Runtime bindings are explicit; the absence of implicit cross-runtime synchronization follows from this topology.

## Alternatives considered
- One Runtime per Organization: rejected as it prevents dev/staging/prod runtimes within one organization.
- One global Runtime with no binding: rejected because access and capability boundaries become implicit.
