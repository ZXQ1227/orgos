# Phase A: API Authentication and Tenant Authorization

## Scope and trust boundary

All business endpoints under `/api/v1` require a signed bearer access token. Liveness/readiness endpoints and the service root remain public for platform probes. Tokens are issued by a trusted identity service; OrgOS validates tokens and enforces their scopes. OrgOS does not expose a self-service token minting endpoint.

The current implementation uses HS256 with a shared high-entropy secret. Configure `API_ACCESS_TOKEN_SECRET` (32+ characters). `APPROVAL_TOKEN_SECRET` remains a compatibility fallback for existing issuers and can be removed after issuer migration. Rotate secrets through a coordinated issuer/API deployment; key IDs and overlapping key rotation are not yet implemented.

## Token contract

Required claims:

| Claim | Meaning |
| --- | --- |
| `iss` | `orgos` |
| `aud` | `orgos-api` |
| `sub` | Stable human or service principal identifier |
| `exp` | Expiration, Unix seconds |
| `org_ids` | Organization UUID strings authorized for this principal |
| `agent_ids` | Agent UUID strings, or `*` for all Agents in authorized organizations |
| `permissions` | Explicit API permissions, or `org.admin` / `*` for administrative principals |

Optional claims: `iat`, `nbf`, and `actor_type` (`human` or `service`). Tokens are rejected for invalid signature, algorithm, issuer, audience, expiration, malformed scopes, or invalid optional time claims.

The token is a signed JWT-shaped compact token. It is not encrypted. Never put secrets or sensitive personal data in claims.

## Authorization model

Authorization is deny-by-default at the API router boundary:

1. Verify the bearer token.
2. Resolve the organization from the URL and require that the principal's `org_ids` contains it (or `*`).
3. Resolve a route permission from HTTP method and path.
4. Enforce the permission before executing the route.
5. Keep resource queries tenant-scoped. A matching organization claim does not authorize access to arbitrary resources in another organization.

Baseline permissions:
- `org.list`, `org.create`
- `org.read`, `org.write`, `org.audit.read`, `tool.audit.read`
- `task.transition`
- `planning.write`, `planning.approve`, `planning.apply`
- `dispatch.recommend`, `dispatch.approve`
- `execution.approve`, `execution.manage`
- `runtime.policy.manage`
- `tool.invoke`, `tool.grant`, `tool.registry.manage`, `tool.approve`
- `tool.recovery.manage`

Sensitive endpoints have explicit permissions. Other GET/HEAD/OPTIONS routes require `org.read`; other write methods require `org.write`. `org.admin` and `*` are administrative bypass permissions and must only be issued to trusted administrators.

Organization creation is a platform-level `org.create` operation. The identity service must provision/issue a subsequent token containing the newly created organization ID before the creator can access organization-scoped endpoints. Organization listing is filtered to the caller's `org_ids`. Agent listings, dispatch candidate pools, run controls, run event/deliverable reads and Tool Call audit reads also enforce `agent_ids`; organization-wide runtime usage requires an all-Agent principal.

## Frontend

The web console accepts an access token in the shared API identity control. It is held in the current browser tab's `sessionStorage`, not localStorage, and attached to API requests by the shared fetch helper. The Tool console uses the same token for privileged operations. The Next.js API proxy forwards the Authorization header.

Do not use a long-lived human password or provider API key as an access token. Use short-lived access tokens and refresh them through the trusted identity provider. A refresh-token flow and sign-in UI are not part of this phase.

## Background execution boundary

The HTTP entry point persists a signed, run-scoped delegation envelope when an authenticated principal creates an executable Agent Run. The Agent Worker verifies that envelope before claiming and executing the run. The Tool Worker verifies the parent run delegation before claiming and immediately before executing a Tool Call. The envelope is audience-restricted to `orgos-worker`, binds one organization, one Agent and one run, and expires after the configured `WORKER_DELEGATION_TTL_SECONDS` (default 3600 seconds). See [Worker Identity Delegation](worker-identity-delegation.md). Live identity-provider revocation/introspection and complete recovery/sandbox execution-time authorization remain outstanding.

Therefore the non-local deployment guard remains in place. Do not mark production authentication complete or enable staging/production until Phase A.2 completes execution-time authorization, revocation policy, and recovery/sandbox identity coverage with negative tests.

## Verification requirements

- Missing, malformed, expired, wrong-signature, wrong-issuer, and wrong-audience tokens return 401.
- A principal outside the URL organization receives 403.
- A principal with tenant access but without the route permission receives 403.
- Cross-tenant resource IDs return 404 and must never leak resource existence.
- All new `/api/v1` routes inherit the central authorization dependency.
- Public health probes remain reachable without credentials.
- Worker/service identities are not inferred from user-controlled headers.
