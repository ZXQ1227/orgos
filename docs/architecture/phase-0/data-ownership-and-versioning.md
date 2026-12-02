# Data Ownership, Persistence, and Portability

Status: **Proposed normative contract**

## 1. Source of truth

PostgreSQL is the authoritative transactional store for Organization, Agent, task, execution, approval, and audit metadata. Redis is ephemeral coordination/cache/queue infrastructure as configured; it is not authoritative business state. MinIO/object storage holds binary artifacts and objects referenced by database metadata. Sandbox-local replay state is scoped to the Sandbox subsystem and is not a substitute for the central audit/evidence record.

## 2. Ownership scopes

Every persisted object declares an ownership scope:

| Scope | Examples | Default replication |
|---|---|---|
| Organization-owned | Organization config, Agent definitions, policies, approved Skills | No implicit cross-runtime replication |
| Runtime-local | Runtime configuration, worker leases, local operational state | Never |
| Agent-private | Agent Memory, private knowledge, personal state | Never |
| Execution-scoped | Checkpoints, events, tool-call state, execution artifacts | Never |
| User/device-scoped | Device registration, sessions, local preferences | Never |

Every tenant-owned row and object metadata record carries Organization ID. Execution and runtime-local records also carry Runtime ID. Artifact access is authorized through the owning Organization and execution scope; unguessable object keys are not authorization.

## 3. Runtime data placement

An Organization may use multiple Runtime environments. Each Runtime stores its operational execution state locally. Organization-owned definitions may be published to another Runtime through an explicit versioned release. Data that is logically Organization-owned does not become globally synchronized merely because it shares an Organization ID.

Cross-runtime transfer requires:
- source and destination Organization/Runtime bindings;
- explicit actor authorization;
- declared transfer manifest and object types;
- schema and asset version;
- secret redaction (credentials are never copied by default);
- integrity checks and validation;
- idempotent import operation;
- audit record and rollback/compensation plan.

## 4. Portability classes

- **Publishable assets**: Agent definitions, Skill packages, workflow definitions, non-secret configuration.
- **Exportable data**: selected Memory, knowledge, and historical records, only with explicit scope and consent.
- **Non-copyable live state**: worker leases, locks, active Sandbox sessions, in-flight tool calls, live checkpoints, and external side-effect state. These require a safe handoff/recovery protocol, not raw database copying.

## 5. Persistence and backup

- Local data is stored in an OrgOS-managed persistent data volume/disk.
- Server data uses persistent PostgreSQL and object-storage volumes.
- Backups must be consistent across database metadata and referenced object storage.
- Backup encryption, retention, restore verification, and key custody are deployment responsibilities with documented product support.
- A successful backup job is not proof of recoverability; restore drills are required.

## 6. Schema migration

Alembic remains the schema migration authority. Released migrations are immutable. Use expand-migrate-contract for multi-version transitions. Test empty-database installation and upgrade from supported prior versions with representative data. Downgrade behavior must be explicit; otherwise document forward recovery.

## 7. Deletion

Organization deletion, Runtime decommission, user removal, and Desktop uninstall are separate operations. Destructive deletion requires explicit authorization, impact preview, retention policy handling, and auditable confirmation. Desktop uninstall preserves data by default.
