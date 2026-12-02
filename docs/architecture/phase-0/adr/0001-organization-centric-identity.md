# ADR-0001: Organization-Centric Identity and Tenancy

Status: Accepted (Phase 0 architecture freeze, 2026-12-02)  
Date: 2026-12-02

## Context
OrgOS already models Organization-owned departments, roles, agents, goals, tasks, and execution records. Current authentication validates externally issued signed bearer tokens; complete built-in user lifecycle and resource-level authorization are not yet present.

## Decision
Organization is the tenant, ownership, and governance boundary. User identity is separate and joins organizations through Membership. A User may belong to multiple Organizations. Roles and permissions are organization-scoped. Devices, Sessions, Service Principals, and Delegations are distinct identities/credentials. All authorization is deny-by-default and resource/action scoped.

## Consequences
- Requires a future built-in identity/session lifecycle or supported OIDC integration.
- Existing token claims require a controlled migration.
- Every tenant-owned resource and background execution path must preserve Organization scope.
- Organization ID in a URL or token claim alone is not sufficient authorization.

## Relations and constraints

- **Constrains ADR-0002**: Runtime registration, binding and execution must preserve Organization scope; Runtime access is an organization-scoped authorization decision, never an implicit global capability.
- **Constrains ADR-0005**: The explicit ownership scope of every object derives from Organization ownership; export/publish manifests must carry and verify it.
- **Constrains ADR-0006**: Deny-by-default, resource/action-scoped authorization applies to every identity class defined here (Users, Devices, Sessions, Service Principals, Delegations), including worker and sandbox paths.
- **Related ADR-0007**: Migration of existing token claims to the identity model is subject to the compatibility policy.

## Alternatives considered
- Organization-specific isolated user accounts: rejected because identity duplication prevents users joining multiple organizations cleanly.
- User-only ownership without Organization tenancy: rejected because team governance and resource isolation become ambiguous.
