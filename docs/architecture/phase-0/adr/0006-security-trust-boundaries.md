# ADR-0006: Security and Execution Trust Boundaries

Status: Accepted (Phase 0 architecture freeze, 2026-12-02)  
Date: 2026-12-02

## Context
OrgOS includes API authentication, worker delegation, Tool Runtime, approvals, Recovery, and an experimental Sandbox. Team deployment expands the threat surface to untrusted clients and multiple tenants.

## Decision
Desktop, model output, and tool output are untrusted. Server-side policy and authorization are authoritative. Worker and Sandbox identities are separate. Authorization and revocation are rechecked at sensitive execution and recovery boundaries. Sandbox is not production-approved until a threat model and adversarial isolation evidence pass. Public exposure is gated on complete resource-level authorization, global revocation, Sandbox identity isolation, and operational hardening.

## Consequences
- Security gates are prerequisites for Team production, not post-launch enhancements.
- Current experimental Sandbox claims remain constrained.
- Tests must include cross-tenant negative cases and revocation races.
- Exactly-once external effects are not claimed without downstream idempotency enforcement.

## Relations and constraints

- **Constrained by ADR-0001**: Deny-by-default resource/action authorization and separate identity classes (workers, sandboxes) are the foundation of every boundary below.
- **Constrains ADR-0003**: Guest isolation must not expose the Docker socket; sandbox hardening evidence is required before hostile-code claims.
- **Constrains ADR-0004**: Desktop and WebView are untrusted; privileged credentials and authorization stay server-side behind the gateway.
- **Constrains ADR-0005**: Publish/export/import flows carry authorization, audit and redaction requirements.
- **Gate**: Public/Team exposure is blocked until resource-level authorization, global revocation, sandbox identity isolation and operational hardening are complete.

## Alternatives considered
- Trust authenticated clients and UI gating: rejected because clients can be modified or compromised.
- Treat container isolation as sufficient: rejected because the current Sandbox is not a hardened hostile-code boundary.
