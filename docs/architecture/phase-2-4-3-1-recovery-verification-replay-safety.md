# Phase 2.4.3.1: Recovery Verification & Replay Safety

## Objective

Make recovery decisions verifiable against the exact ToolCall contract and prevent an operator retry from silently changing the identity of the original operation.

## Immutable tool contract

- Tool definitions expose a JSON Schema output contract and a replay policy.
- ToolCall creation snapshots both contracts beside the existing tool version, input hash and idempotency key.
- Execution validates the executor result against the ToolCall snapshot, not a mutable registry's latest output schema.
- Recovery success validates the operator-supplied result against that same snapshot and requires a signed receipt whose details.result equals the exact result or whose details.result_hash equals its canonical SHA-256.
- Historical ToolCalls without a trustworthy schema snapshot fail closed for confirmed success. Recreate them under the current registry contract rather than guessing.

Built-in contracts:
- calculator: object with required numeric value, no additional properties.
- python_sandbox: object with stdout, stderr, and integer exit_code.

## Signed downstream evidence adapter contract

orgos_api.recovery_evidence defines canonical JSON serialization and HMAC-SHA256 verification. A trusted adapter implements `RecoveryEvidenceAdapter.inspect(query)` from `orgos_api.recovery_adapters`. The query includes the original organization, case, episode, ToolCall ID, tool code/version, idempotency key and input hash. The adapter authenticates to its own downstream system and returns a `RecoveryEvidenceReceipt` with a stable receipt ID and one of `succeeded`, `not_executed`, or `unknown`.

The adapter registry is an explicit source-ID allow-list; duplicate registrations and unknown source lookups fail closed. `sign_recovery_receipt` produces the `sha256=<hex>` signature accepted by the evidence API. Deployments must register concrete adapters in their composition root and provide source-specific secrets from a secret manager. No generic HTTP connector or arbitrary endpoint execution is enabled by this interface.

Configure ORGOS_RECOVERY_EVIDENCE_HMAC_KEYS as a JSON object mapping organization-and-source identifiers (organization UUID + colon + exact source ID) to high-entropy shared secrets (at least 32 characters). Keys are tenant-scoped so one tenant adapter cannot sign receipts for another. Example shape (use a secret manager in production):

{"<organization-uuid>:billing-api":"replace-with-a-random-secret-of-at-least-32-characters"}

Signatures are bound to organization, case, episode, ToolCall ID, tool code/version, original idempotency key, input hash, receipt ID and observed outcome. A receipt therefore cannot be copied to another tenant, ToolCall, replay identity or later episode. Reusing the same receipt ID with the same signed payload is idempotent; reusing it with different content is rejected. A signed `succeeded` receipt can authorize only confirmed success, and a signed `not_executed` receipt can authorize only confirmed-not-executed replay. Receipts older than 15 minutes or with invalid/unknown signatures remain visible as unverified assertions and cannot authorize resolution. Operator notes remain useful context but never count as trusted external evidence.

This HMAC contract proves possession of a configured shared key, not that the source system itself is uncompromised. Production adapters should keep keys in a secret manager, authenticate their source connections, rotate keys, and restrict which services can sign each source identity.

## Replay identity and policy

- Recovery never creates a replacement ToolCall. A confirmed-not-executed decision requeues the same row, preserving its original idempotency_key, input JSON/hash, tool version and replay-policy snapshot.
- The decision event and organization audit event record the idempotency key, tool version, replay policy, input hash and episode.
- Approval is cleared and reissued against the same immutable call scope when required.
- manual_only means no automatic retry after ambiguity; an operator must provide a signed, current downstream receipt and explicitly decide the action.
- Downstream exactly-once behavior is not claimed unless a concrete tool adapter forwards the same idempotency key to a downstream system that enforces it. A status-query adapter must prove non-execution before a replay. Tools without either contract remain manual-only.

## Concurrency and crash safety

- Recovery-case creation first locks the ToolCall row. Concurrent workers therefore serialize on the stable parent row even when no case exists yet, avoiding the absent-row FOR UPDATE race.
- Hash-chain appends lock the case row before reading the current chain head. Concurrent appends serialize and each event references the preceding committed hash.
- Resolution keeps the ToolCall -> RecoveryCase -> AgentRun lock order and retains the optimistic case-version check.
- A transaction crash before commit leaves neither a partial case transition nor a partial audit append. A retry after commit observes the existing case and episode.

## Live end-to-end verification

A gated integration test uses a real OpenAI-compatible provider to request a tool call, executes the real calculator runtime, simulates a lost completion acknowledgement, reconciles the original ToolCall using a signed receipt, resumes the provider conversation with one tool result, and asks the provider for its final turn.

Set AGENT_RUNTIME_API_KEY, ORGOS_LIVE_PROVIDER_MODEL, and DATABASE_URL to enable it. Without those values it is explicitly skipped; mock-provider tests are not counted as live-provider coverage.

The live test uses a pure calculator to validate orchestration. It does not claim to validate an arbitrary external side-effecting tool. Each production side-effect adapter still needs its own contract and sandboxed integration test against a downstream test environment.

## Acceptance criteria

- Tool execution and operator recovery reject outputs outside the exact ToolCall output schema.
- Unsigned, stale, wrong-episode or tampered receipts cannot resolve a case.
- A confirmed-not-executed replay preserves the same ToolCall and idempotency key.
- Concurrent case opening creates one case and one initial chain event.
- Concurrent event appends preserve a valid hash chain.
- The gated live test proves Provider -> Tool -> Recovery -> Provider result delivery.

## Adapter and receipt hardening follow-up

- `RecoveryEvidenceQuery` and `RecoveryEvidenceReceipt` are immutable typed contracts. Concrete source adapters own downstream authentication, lookup semantics, timeouts and interpretation of authoritative source responses.
- `RecoveryEvidenceAdapterRegistry` provides explicit registration and lookup. This phase defines the extension point; it does not pretend that a billing, payment, webhook or arbitrary HTTP connector is preconfigured.
- Signed receipts include the exact original ToolCall identity. The API checks the signature before treating an event as trusted.
- A receipt ID is unique within its Recovery Case episode. Exact duplicate submissions return the existing case without appending another hash-chain event; conflicting reuse returns HTTP 409.
- The receipt's declared outcome must match the requested resolution. Unknown outcomes can support investigation but cannot authorize success or replay.
- The signature is a shared-secret authenticity mechanism. It does not replace authenticated downstream queries, source-side audit, key rotation, or independent controls against a compromised source.
