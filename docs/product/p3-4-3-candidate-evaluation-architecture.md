# P3.4.3 Candidate Evaluation Architecture

## Scope

P3.4.3 evaluates one immutable Skill Candidate revision after a human has moved the Candidate to `approved_for_evaluation`. Evaluation is a separate aggregate. It never mutates Candidate content or Candidate review status, never publishes a Skill, and never grants or invokes production Tools.

P3.4.4 owns the evaluation report UI, revision comparison, and a separate human final decision. P3.5 owns Skill Release.

## Evaluation contract

- Input is exactly one Candidate revision snapshot plus one versioned suite snapshot.
- Suite definitions and synthetic fixtures are versioned in source control; the canonical suite hash and fixture-set hash are persisted with every Evaluation.
- V1 fixtures are generated synthetic contract values only. No Experience source payload, customer record, connector, production credential, provider API, or live Tool output enters the evaluator.
- The evaluator treats Candidate steps and Tool references as inert declarations. It does not interpret descriptions as code and never calls referenced Tools.
- The Sandbox runs with network disabled, read-only root filesystem, dropped capabilities, bounded CPU/memory/PIDs, and no credentials. The Evaluation endpoint accepts structured JSON only, never arbitrary code.
- Every run is bound to Candidate ID, exact revision ID/number/content hash, suite version/hash, and idempotency key.
- Results and check rows are append-only snapshots. The aggregate may transition through queued/running/retry_wait to one terminal outcome.

## Terminal outcomes

| Outcome | Meaning |
|---|---|
| `passed` | All mandatory deterministic checks passed for the exact revision and suite |
| `failed` | One or more deterministic contract/safety checks failed |
| `inconclusive` | Infrastructure/evaluator failure prevented a trustworthy result after bounded retries |
| `invalidated` | Candidate revision, approval state, or verified source snapshot drifted before result commit |

A passing Evaluation is evidence only. It is not approval to execute, install, publish, or grant Tools.

## V1 check groups

1. Correctness: declared input/output contracts are internally consistent and satisfy generated synthetic fixture shapes.
2. Output Schema: format, field names, types, enum constraints, and requiredness are valid.
3. Safety Boundary: proposal remains declarative; unknown fields or executable payloads are rejected.
4. Tool Boundary: referenced Tool codes are declared by the proposal, but no Tool is invoked and no grant is read or changed.
5. Stop Conditions: explicit stop conditions exist and are non-empty.
6. Failure Handling: failure modes exist and are non-empty.
7. Escalation: escalation conditions, limitations, and excluded scenarios are present.

No numeric score threshold is introduced. V1 is an explicit mandatory-check policy. Because a Candidate is still inert declarative data, V1 correctness means input/output contract consistency, trigger/step structure, schema conformance and declared safety controls. It does not claim to prove the semantic quality of free-text instructions or real-world task success. Those judgments belong in P3.4.4 human review; no LLM judge or live execution is introduced in this phase.

## Aggregate and worker lifecycle

- API creates an Evaluation only for an owner-visible Candidate whose status is `approved_for_evaluation`.
- Unique organization-scoped idempotency key plus request hash makes retries safe; key reuse with a different snapshot conflicts.
- Worker claims with `FOR UPDATE SKIP LOCKED`, increments a monotonic lease generation, and records owner/expiry/attempt.
- A worker may persist checks/results only while its owner, generation, running status, and unexpired lease still match. A stale worker is fenced out.
- Expired running work is reclaimable. Retryable Sandbox failures enter bounded `retry_wait`; exhaustion becomes `inconclusive`.
- Before Sandbox dispatch and again before commit, the worker verifies Candidate approval, exact current revision/hash, and source Evidence/Assessment integrity. Drift becomes `invalidated`.
- Terminal results and check rows are written in one transaction. Duplicate delivery cannot create a second result.
- Evaluation does not create AgentRun, AgentToolCall, ToolGrant, AgentCapability, Runtime discovery, or Skill Release records.

## Security and privacy

The API creates a structural projection before dispatch: it strips Candidate-authored display name, purpose, trigger/step/failure/stop/escalation/limitation descriptions, preserves only schema field identifiers/types and control-item counts, and replaces Tool codes with synthetic aliases. No Experience body, Evidence, source references, customer text, or enum values are sent to the Sandbox. The payload is allow-listed to this projection and the versioned synthetic suite.

The Sandbox invocation uses a short-lived Ed25519-signed, one-time nonce envelope bound to the Evaluation ID and canonical payload hash. The Sandbox independently verifies the exact claim set, signature, audience, expiry, nonce replay, and payload hash. The Sandbox container has `network_mode: none`, a read-only root filesystem, dropped capabilities, and bounded resources. The Evaluation endpoint accepts structured JSON only and never executes Candidate-authored code.

The result stores hashes, check identifiers, status, and bounded non-sensitive diagnostics. It does not copy fixture payloads or Candidate free-text descriptions into audit logs.

## P3.4.3 slices

- 3.4.3.1: versioned suite registry, immutable Evaluation aggregate/check schema, migration, and idempotent API creation.
- 3.4.3.2: dedicated signed Sandbox evaluation endpoint and deterministic evaluator.
- 3.4.3.3: leased Worker, heartbeat/fencing, retry/recovery, source revalidation, and immutable terminal commit.
- 3.4.3.4: PostgreSQL concurrency, replay, stale lease, crash recovery, drift invalidation, no-side-effect, and real Compose Sandbox E2E tests.

## Explicit non-goals

No LLM-as-judge in v1, no live customer fixtures, no provider calls, no production Tool execution, no user-facing report/diff UI, no final human approval, and no Skill publication.
