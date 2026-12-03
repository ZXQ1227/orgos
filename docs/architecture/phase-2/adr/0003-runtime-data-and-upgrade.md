# ADR-0003: Runtime Data Ownership and Upgrade Safety

- Status: Proposed
- Date: 2026-12-03
- Phase: 2

## Context

The current launcher copies service source into the application bundle and Compose named volumes own persistent service state. App replacement must not delete user data. Runtime upgrades must not leave the database in an ambiguous partially migrated state.

## Decision

Separate immutable Runtime release artifacts from mutable user data.

- Immutable release artifacts are versioned and may be replaced after validation.
- Runtime registry records desired state, backend identity, release version, and schema version.
- Persistent PostgreSQL/object-store/VM data lives under the OrgOS Application Support data root.
- Cache data is disposable and never contains the only copy of user data.
- Keychain stores secrets; ordinary registry files contain secret references, not secret values.
- Uninstall removes application/runtime binaries by default and preserves user data. Data deletion is a separate explicit action.

Every upgrade must acquire a per-Runtime lock, verify free disk space, create and verify a recoverable backup, stage new artifacts, apply a declared migration, run readiness/smoke checks, and activate only after validation. If rollback is unsafe due to an irreversible schema migration, enter maintenance/recovery mode rather than repeatedly restarting.

## Consequences

- Desktop, Supervisor, Runtime release, backend image, and DB schema have independent version identifiers.
- Backup/restore correctness becomes a release gate.
- No direct copying of a live PostgreSQL data directory or VM disk as a substitute for a consistent backup.
