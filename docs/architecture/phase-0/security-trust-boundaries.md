# Security and Trust Boundaries

Status: **Proposed normative requirements**

## 1. Trust zones

```mermaid
flowchart TB
  C[Desktop / Web Client - untrusted input] -->|HTTPS / WSS| G[API Gateway]
  G --> I[Identity + Authorization]
  I --> CP[Organization Control Plane]
  CP --> Q[Durable Queue / DB]
  Q --> W[Agent / Tool Workers]
  W --> P[Policy + Tool Runtime]
  P --> S[Sandbox - isolated execution]
  W --> DB[(PostgreSQL)]
  S -->|bounded protocol only| W
  G -->|audit| DB
  W -->|audit + evidence| DB
```

The client is not trusted. Runtime services authenticate one another. Workers and Sandbox are separate principals. A model provider is an external processor, not an authority. Tool output and model output are untrusted data.

## 2. Mandatory controls

- TLS for remote traffic; private IPC for local management.
- Deny-by-default authorization at route, resource, action, and execution boundaries.
- Tenant predicates in database queries and tenant-aware cache/object keys.
- Short-lived credentials with audience, scope, expiry, and revocation.
- Worker service identity and run-scoped delegation.
- Recheck authorization before sensitive Tool execution and Recovery Replay.
- Approval bound to organization, actor, action/resource hash, and expiry.
- Audit records for identity, policy, approval, execution, revocation, recovery, and administrative changes.
- Secrets never placed in prompts, client logs, Sandbox mounts, or transferable Agent/Skill packages.
- No public exposure of database, Redis, MinIO administration, Worker control, or Sandbox sockets.

## 3. Sandbox

The current Python Sandbox is experimental containment, disabled by default, and is not approved as a hostile-code or production multi-tenant security boundary.

Production approval requires a threat model and evidence for:
- tenant identity propagation and verification;
- no host/container credential leakage;
- kernel and container escape assumptions;
- syscall and capability restrictions;
- resource exhaustion controls;
- filesystem and network isolation;
- protocol schema validation;
- crash, replay, and revocation races;
- cross-tenant negative tests and independent security review.

## 4. Revocation and long-running work

Revocation is a distributed state transition, not merely token deletion. It must reach API sessions, event streams, worker claims, active execution checks, tool grants, Sandbox invocation, and Recovery. Long-running tasks follow explicit stop/drain/hold policy. A stale worker must be fenced from committing after losing authority or lease ownership.

## 5. Recovery safety

Recovery must preserve the original execution and idempotency identity, verify evidence, re-evaluate current authorization, and prevent duplicate or unauthorized replay. Exactly-once external side effects are not guaranteed unless the downstream system enforces the same idempotency key and that behavior is verified.

## 6. Deployment gate

Until resource-level authorization coverage, global identity revocation, Sandbox identity isolation, and remote operational hardening are proven by negative tests, OrgOS must not be marketed or deployed as a production multi-tenant service for untrusted users/networks. Self-hosting does not remove this gate.
