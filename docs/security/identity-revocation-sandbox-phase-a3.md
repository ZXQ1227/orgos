# Phase A.3: Global Identity Revocation, Sandbox Identity Boundary, and Recovery Authorization Closure

Status: implementation plan  
Target branch: `security/phase-a3-identity-sandbox-recovery`  
Base: Phase A.2 merge commit `5621fa840043a6f5b6ee436a9fd339cae9dbd6ef`

## 1. Security invariants

1. A verified identity is not necessarily an active identity. Every privileged boundary must check both token validity and current revocation state.
2. Identity scope is attenuated, never expanded, as work moves from API -> Agent Run -> Tool Call -> Sandbox invocation.
3. No caller-supplied header, Tool input field, environment variable, or Sandbox output may establish actor identity or authorization.
4. Every decision is tenant-bound and resource-bound. A resource UUID is not proof of access.
5. Revocation is monotonic. A revoked subject, session, credential, service principal, delegation, or invocation cannot become active through retry or replay.
6. If the revocation authority or identity verification state is unavailable, privileged work fails closed.
7. Recovery is a privileged state transition, not a maintenance shortcut. Evidence, approval, and replay are separately authorized.
8. The current container Sandbox remains experimental. This phase establishes identity isolation and invocation authorization; it does not certify hostile-code containment or production multi-tenant isolation.

## 2. Global Identity Revocation

### 2.1 Durable records

Introduce normalized revocation records (exact table split to be finalized against existing migration conventions):

- `identity_revocations`: immutable revocation event, subject type/id, optional organization, actor type/id, reason, request/idempotency key, timestamp, metadata hash.
- `identity_sessions` or session references: issuer + session identifier (`sid`), expiry and status metadata when available.
- Credential revocation index: issuer + token identifier (`jti`) and token fingerprint. Never persist raw bearer tokens.
- Service-principal lifecycle: stable principal ID and active/revoked status, with organization binding where applicable.

Unique constraints must make repeated identical revocations idempotent while preventing reuse of a request key for a conflicting target. Add indexes for subject, session, credential fingerprint, service principal and organization lookup.

Do not infer a session ID or token ID if the issuer does not provide a stable claim. In that case, support subject-wide revocation and document the narrower guarantee.

### 2.2 Token contract

Extend the trusted issuer contract to require a stable `jti` for per-token revocation and `sid` for session-wide revocation. Keep `iss`, `aud`, `sub`, `exp`, `org_ids`, `agent_ids`, and `permissions` validation. Validate optional `iat` / `nbf` with strict integer checks (booleans are not valid timestamps).

The verifier must check:
- token signature, algorithm, issuer, audience, expiry and scope shape;
- subject/service-principal active state;
- matching `jti`, `sid`, subject and organization revocations;
- any configured issuer/key status needed for trust.

Use a short-lived cache only if revocation propagation has a documented maximum delay and explicit invalidation. The initial implementation should favor a database-backed authoritative check. Database unavailability must produce a service failure, not an allow decision.

### 2.3 Enforcement points

Centralize an `assert_identity_active(actor, resource_scope, session)` operation and call it at:
- API bearer authentication before route authorization;
- Agent Run claim and immediately before provider-start authorization;
- after provider return, before persisting results or creating Tool Calls;
- Tool Call claim and under the same parent-run serialization boundary immediately before executor side effects;
- Recovery evidence, resolution, approval and replay;
- Sandbox invocation issuance and, where practical, Sandbox-side verification.

Existing Phase A.2 per-run delegation revocation remains independent and must be checked in addition to global identity revocation.

### 2.4 Concurrency semantics

For database-controlled transitions, lock the relevant identity/revocation row and the execution aggregate in a consistent lock order. Revocation must commit before a later authorization check can pass. Define and test the linearization point for:
- API request authorization;
- Agent provider-start event;
- Tool side-effect start;
- Recovery replay enqueue;
- Sandbox process start.

An external provider request already accepted cannot be reliably interrupted. Its result must be discarded if revocation is observed before result persistence. A side effect already committed by an external system cannot be undone by local revocation.

## 3. Sandbox Identity Boundary

### 3.1 Invocation envelope

Create a separate signed envelope for each Sandbox invocation. Minimum claims:

- issuer and audience dedicated to Sandbox;
- actor subject and actor type;
- organization ID, Agent ID, Agent Run ID, Tool Call ID;
- Tool code and immutable Tool version;
- effective permission set (minimum necessary, never the source token's broad permissions);
- invocation ID / unique nonce;
- issued-at and short expiry;
- parent delegation ID and revocation generation/version;
- audit correlation ID and payload/input hash.

Bind the signature to a canonical JSON representation. Use a dedicated secret/key and audience, not the API access-token secret by default. Never forward the original bearer token, provider key, database URL, or ambient process credentials.

### 3.2 Verification

Before executing user code, verify signature, issuer, audience, expiry, nonce uniqueness, all IDs against the server-side invocation record, tool code/version, input hash and effective permissions. Reject:
- missing or malformed envelope;
- expired, future-issued, or tampered envelope;
- organization, Agent, Run, ToolCall or Tool version mismatch;
- duplicate/replayed invocation ID;
- revoked actor/session/credential/delegation;
- permission outside the Tool grant and parent delegation intersection.

The Sandbox response must be correlated to the same invocation ID and input hash. Treat output as untrusted data and validate it against the immutable output schema in the API/Tool Runtime, not only inside the Sandbox.

### 3.3 Isolation boundary

Retain current no-network, private Unix socket, non-root, read-only filesystem, capability-drop, resource-limit and no-secret-mount controls. Do not mount the Docker socket, host paths, API credentials or provider credentials. Keep Python disabled by default. Document that container identity checks do not mitigate kernel/container-runtime escape.

## 4. Recovery Authorization Closure

### 4.1 Distinct permissions

Map each action to a least-privilege permission rather than one broad recovery permission:

- list/read recovery case;
- append evidence;
- record operator investigation;
- confirm downstream outcome;
- approve replay;
- execute/requeue replay.

The exact permission names must be added to the central route authorization mapping and verified in route-level tests. Existing organization and Agent scopes remain mandatory.

### 4.2 Final transition checks

Under row locks on Recovery Case, Tool Call and parent Agent Run, re-check:
- current actor signature and global revocation status;
- parent delegation validity and per-run revocation;
- organization and Agent membership;
- Tool registry enabled state, version, side-effect mode and grant;
- immutable input/output schema snapshots;
- original idempotency key, input hash, Tool version and recovery episode;
- evidence signature and exact outcome/result binding;
- expected case version and replay policy.

Replay authorization must be a fresh, explicit decision. Where separation of duties is enabled, the replay approver must differ from the operator who supplied the decisive evidence or requested the replay. A replay must preserve the original downstream idempotency key; never generate a replacement key to bypass deduplication.

### 4.3 Audit attribution

Use the verified actor type and subject for all recovery audit events. Do not hardcode `human` when a service principal is allowed. Record permission decision, case/episode, ToolCall, evidence references/hashes, decision, approver, replay identity and denial reason. Do not log credentials or raw bearer tokens.

## 5. Security E2E matrix

| Boundary | Negative scenario | Expected result |
|---|---|---|
| API | expired, revoked `jti`, revoked `sid`, revoked subject | 401; no business mutation |
| API | inactive/revoked service principal | 401/403 according to issuer contract; no mutation |
| API | tenant or Agent ID guessed from another tenant | indistinguishable 404 for resource reads; no mutation |
| Agent Worker | revocation races with claim/provider start | one serialized winner; no provider start if revocation commits first |
| Agent Worker | revocation while provider request is in flight | returned result discarded; no Tool creation |
| Tool Worker | revocation races with claim/side effect | no side effect if revocation wins serialization |
| Sandbox | forged, expired, wrong-audience or cross-tenant envelope | reject before code execution |
| Sandbox | replayed invocation nonce or mismatched input hash | reject; no second execution |
| Tool | malicious payload asks for broader permissions or another tenant's resource | deny; identity comes only from verified envelope and server-side records |
| Recovery | unauthorized evidence/resolve/replay action | 403; no state transition |
| Recovery | stale case version, changed Tool grant/version, changed idempotency identity | 409; no replay |
| Recovery | same operator attempts prohibited self-approval | 403/409; no replay |
| Worker | crash before/after external side effect | unknown outcome; no blind replay |
| Recovery | duplicate submission or concurrent resolve | idempotent exact duplicate or 409 conflict; chain remains valid |

Tests must exercise real API -> database -> Worker -> Tool -> Sandbox/Recovery paths where feasible, not only helper functions. Use deterministic barriers/hooks for race tests instead of timing sleeps.

## 6. Delivery sequence

1. **A.3.1 Revocation foundation**: schema, migration, revocation service, token `jti`/`sid` contract, API enforcement and revocation API.
2. **A.3.2 Worker propagation**: subject/session/token/service-principal checks at Agent and Tool claim/start/commit boundaries; deterministic race tests.
3. **A.3.3 Sandbox identity**: signed per-invocation envelope, nonce/replay store, server-side binding, output correlation/schema validation and negative tests.
4. **A.3.4 Recovery closure**: permission decomposition, actor attribution, separation of duties, final locked rechecks and replay race tests.
5. **A.3.5 Security E2E and status**: cross-tenant, malicious Tool, crash/recovery and end-to-end negative suite; update system status and threat model from observed test evidence.

After each slice run Ruff, Alembic upgrade/check, targeted tests and full pytest as appropriate. Final acceptance additionally requires web build and Compose smoke. Keep the non-local deployment guard enabled throughout and after this phase until independent security review approves changing it.

## 7. Open implementation decisions

- Which trusted issuer(s) will guarantee stable `jti`, `sid`, and service-principal lifecycle events?
- Is revocation scope global per subject, issuer-scoped, or organization-scoped for each principal class?
- Which actions require two-person control, and is that policy configurable per organization or mandatory for all replay?
- Does the Sandbox need to verify the envelope independently in its own process, or is an authenticated private-socket API gateway the authoritative verifier? Prefer independent verification plus server-side invocation binding if operationally feasible.


## 8. Implementation notes (2026-12-01)

### A.3.3 first implementation slice

The first Sandbox identity slice is implemented on `security/phase-a3-identity-sandbox-recovery`:

- The Tool Worker signs each invocation with a dedicated Ed25519 private key. The private key is configured only in the Tool Worker; the Sandbox receives only the public key. Neither key is reused from the API access-token or approval-token secret.
- The signed claims bind the source principal issuer/subject/type, organization, Agent, Agent Run, Tool Call, Tool code/version, effective `sandbox.execute` capability, invocation ID, nonce, short `iat`/`exp`, parent delegation ID, subject revocation generation, audit correlation ID and canonical code input hash.
- The API persists an invocation record before dispatch. It re-locks the parent run and source subject after persisting the record, compares the current revocation generation, and holds the shared subject lock through Sandbox execution and result persistence. A revocation committed in the issuance gap prevents process start.
- The Sandbox independently verifies Ed25519 signature, issuer, audience, claim shape, expiry, tool identity, exact effective permission, UUID fields and input hash before starting code.
- A persistent SQLite replay ledger in a Sandbox-only named volume atomically consumes invocation ID and nonce before code execution. A duplicate, unavailable replay store, missing public key or invalid envelope fails closed.
- The response carries invocation ID and input hash. The Tool Worker verifies both and validates the result against the immutable Tool Call output-schema snapshot before persisting it.
- The Unix socket is restricted to mode 0600 in a mode-0700 directory. The trusted Sandbox supervisor retains only CHOWN/DAC_OVERRIDE/KILL/SETUID/SETGID capabilities; each concurrent invocation receives a distinct random unprivileged UID/GID and a private mode-0700 working directory. The replay database is root-owned and inaccessible to the code process.
- Python execution remains disabled by default. This is an identity/replay boundary, not a claim that a container is a complete hostile-kernel-code isolation boundary.

### Required runtime configuration

Generate one dedicated Ed25519 keypair and configure:
- `SANDBOX_SIGNING_PRIVATE_KEY` only for `tool-worker`;
- `SANDBOX_SIGNING_PUBLIC_KEY` only for `sandbox`;
- `SANDBOX_INVOCATION_TTL_SECONDS` to a short lifetime (the signer caps it at 60 seconds).

The example key-generation command is in `.env.example`. Do not commit generated keys.

### Validation status

The implementation has targeted tests for signature verification, tampering, wrong audience, permission expansion, expiry, input-hash binding, response correlation, duplicate nonce consumption and rejection before process creation. Full Ruff, Alembic upgrade/check, pytest and Compose Smoke validation are still required against the final PR head. Do not enable Python execution in non-local environments or merge based only on the presence of these tests.
