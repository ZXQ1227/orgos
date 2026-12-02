# Organization and Identity Model

Status: **Proposed normative domain model**

## 1. Core model

Organization is the tenant, ownership, and governance boundary. User is a human identity. Membership connects a User to an Organization and grants organization-scoped access.

```mermaid
flowchart TB
  U[User Identity] --> M[Membership]
  O[Organization] --> M
  M --> R[Role / Permission Grants]
  O --> B[Runtime Binding]
  B --> RT[Runtime]
  O --> A[Organization-owned Agent]
  A --> E[Execution]
  RT --> E
  E --> D[Delegation]
  D --> W[Worker / Service Principal]
```

## 2. Entity responsibilities

| Entity | Ownership / responsibility |
|---|---|
| User | Global human identity; credentials and account lifecycle |
| Organization | Tenant root, policies, members, business resources |
| Membership | User-to-Organization relationship, status, role assignments |
| Role | Named organization-scoped permission bundle |
| Permission | Action on resource type/scope; deny by default |
| Device | Registered client instance; independently revocable |
| Session | Authenticated session with expiry, rotation, and revocation |
| Service Principal | Non-human service/worker identity |
| Delegation | Short-lived, bounded authority for a specific execution or action |
| Runtime | Execution environment identity, independent of user identity |
| Runtime Binding | Authorization for an Organization to use a Runtime |

## 3. Cardinality

- User ↔ Organization: many-to-many through Membership.
- Organization ↔ Runtime: many-to-many through Runtime Binding.
- Runtime may host many organizations; this requires tenant isolation.
- Organization may use multiple runtimes for different environments.
- Every tenant-owned resource has exactly one owning Organization.
- Every Execution has exactly one Organization and one Runtime.
- A user may be an administrator in one Organization and a viewer in another.

## 4. Authorization

Authorization is deny-by-default and evaluates:
1. authenticated principal and credential validity;
2. active Organization Membership or service grant;
3. requested action and resource scope;
4. Runtime Binding and capability constraints;
5. risk policy, approval, budget, and delegation constraints;
6. current revocation state.

Organization path IDs and resource IDs supplied by a client are not authorization. Queries must be tenant-scoped in SQL predicates. Nested resources, event streams, caches, artifacts, recovery records, and worker claims must preserve the same scope.

## 5. Credential model

Target model:
- Built-in self-hosted identity service issues and revokes user sessions/tokens.
- OIDC/SSO may be added as an external identity provider integration.
- Access tokens are short-lived and audience-restricted.
- Refresh/session credentials are rotated and stored securely.
- Device revocation and user revocation are distinct operations.
- Workers use service identities and short-lived run-scoped delegation, not copied user refresh tokens.
- Secrets are stored in OS credential storage on Desktop and a dedicated secret-management mechanism on Server.

Current-mainline note: OrgOS currently validates externally issued signed bearer tokens; it does not yet provide this complete identity-provider lifecycle. Existing JWT claims must not be treated as the final membership schema.

## 6. Revocation

Revocation must cover:
- user disabled;
- membership removed or suspended;
- device revoked;
- session revoked;
- service principal disabled;
- delegation revoked or expired;
- Runtime Binding disabled.

Revocation must propagate to API requests, worker claim and execution, tool execution, Sandbox invocation, event subscriptions, and Recovery/Replay. Long-running work follows explicit policy: stop immediately, drain safely, or hold for operator decision. No credential may grant authority indefinitely after its source membership or delegation is revoked.

## 7. Migration constraints

Do not introduce a new identity schema until existing organization IDs, token claims, route policies, worker delegation, and tests are inventoried. Migration must preserve existing organization-owned resources and define a transition for trusted external issuers.
