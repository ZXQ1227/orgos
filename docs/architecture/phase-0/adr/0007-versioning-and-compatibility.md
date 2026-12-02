# ADR-0007: Independent Versioning and Compatibility

Status: Accepted (Phase 0 architecture freeze, 2026-12-02)  
Date: 2026-12-02

## Context
Desktop, Local Runtime, Remote Server, API, schema, and transferable Agent/Skill assets have different release and upgrade lifecycles.

## Decision
Version Desktop, Runtime, API, Runtime Contract, Schema, and asset package formats independently. Each release publishes an explicit compatibility matrix. Use Alembic for immutable forward migrations and expand-migrate-contract for multi-release schema transitions. Backup and restore/forward-recovery are mandatory parts of upgrade design.

## Consequences
- Desktop cannot silently upgrade Runtime or Schema.
- Server bundles pin service image digests.
- Unsupported required contract versions fail closed.
- Upgrade tests must include representative persisted data, not only empty databases.

## Relations and constraints

- **Constrains ADR-0002**: The Runtime Contract is versioned independently; unsupported required versions fail closed rather than guessing.
- **Constrains ADR-0003**: VM image distribution and upgrades must respect the compatibility matrix; desktop cannot silently upgrade Runtime or Schema.
- **Constrains ADR-0005**: Manifests and asset package formats are versioned; expand-migrate-contract applies to multi-release schema transitions.
- **Cross-cutting**: Every component decision above inherits backup/restore and representative-data upgrade-test requirements.

## Alternatives considered
- One monolithic OrgOS version: rejected because independently deployed components cannot safely infer compatibility from one number.
- Automatic schema downgrade on failure: rejected because destructive migrations may not be reversible.
