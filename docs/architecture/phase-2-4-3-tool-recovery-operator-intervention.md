# Phase 2.4.3: Tool Runtime Recovery & Operator Intervention

## Objective

Turn an ambiguous tool execution into a controlled, evidence-backed operator workflow. An `unknown_outcome` is neither success nor failure and must never be delivered to the Agent as an ordinary tool error while reconciliation is pending.

## State model

```text
ToolCall: unknown_outcome
        |
        v
RecoveryCase: open
        |
        +-- append external evidence (one or more records)
        |
        +-- confirmed_succeeded
        |       -> ToolCall completed with operator-verified result + output hash
        |       -> RecoveryCase resolved
        |       -> existing worker terminal-result delivery resumes the parent Agent
        |
        +-- confirmed_not_executed
        |       -> verify tool definition and Agent grant are still enabled/current
        |       -> clear previous approval and execution result
        |       -> ToolCall queued or awaiting_approval
        |       -> RecoveryCase resolved
        |
        +-- inconclusive
                -> keep ToolCall unknown_outcome
                -> keep RecoveryCase open
                -> collect more evidence; never retry
```

## Evidence protocol

- Evidence is append-only through the API. There are no update/delete routes.
- Supported evidence types: provider lookup, downstream lookup, webhook delivery, transaction receipt, operator note, and external reference.
- Each record stores source, external reference, observed timestamp, summary, bounded JSON details, the active episode number, and a SHA-256 digest of the details.
- Evidence payloads are limited to 16 KB and reject credential-like keys such as token, password, secret, API key, or authorization.
- Evidence is an operator assertion about an external source, not a cryptographic proof that the external source itself is authentic. The operator must verify the source independently.

## Operator authorization

All recovery endpoints require a signed identity token with:
- `tool.recovery.manage`
- organization scope
- Agent scope (or `agent_ids: ["*"]` for organization-wide recovery operations)

The list endpoint filters cases by the token's Agent scope. Case detail, evidence append, and resolution re-check the specific Agent scope.

## Resolution rules

### Confirmed success
- Requires at least one evidence record and a verified JSON result payload.
- Stores the operator-verified result on the original ToolCall.
- Calculates the canonical output SHA-256.
- Marks the ToolCall completed; the worker's existing terminal-result delivery resumes the provider loop exactly once.

### Confirmed not executed
- Requires at least one evidence record.
- Refuses requeue if the parent run is cancelled, the tool or Agent grant is disabled, or the tool version/side-effect policy changed.
- Clears prior approval, output, error and lease fields.
- Requeues the same ToolCall using its original idempotency key. Approval-required tools return to `awaiting_approval`, forcing a fresh approval against the unchanged input scope.
- This is safe only because an operator has verified that the external action was not accepted or performed.

### Inconclusive
- Records the operator's decision but leaves the case open and the ToolCall in `unknown_outcome`.
- The parent Agent remains suspended. Unknown results are not sent back to the model as a tool error.

## Audit integrity

- Every case opening, evidence append and decision creates a ToolRecoveryEvent and a corresponding organization AuditEvent.
- Recovery events form a per-case SHA-256 hash chain over event ID, organization, case, type, actor, payload, timestamp and previous event hash.
- API reads recalculate the chain and return `chain_valid`.
- This is tamper-evident within the database. It is not a signature from an external trust anchor; a privileged database administrator able to rewrite all rows can recompute the chain. Export or externally anchor chain heads for stronger non-repudiation.

## Data migrations

- `0013_tool_recovery_cases`: recovery case and event tables; backfills existing unknown-outcome calls into open cases.
- `0014_tool_recovery_event_hash_chain`: adds previous/event hashes and backfills existing recovery events.
- `0015_tool_recovery_episode`: tracks repeat incidents on the same ToolCall; prior-episode evidence cannot authorize a new decision.

## Operator Console

The Tool Console includes:
- Open recovery case list, scoped to the current identity token.
- Case timeline with actor, event type, timestamp and event hash.
- Evidence append form.
- Three explicit decisions: confirmed success, confirmed not executed, and inconclusive.
- Visible hash-chain verification status.

## Deliberate limitations

- Downstream status lookup is currently operator-driven. This phase provides a normalized evidence contract; it does not claim that generic providers or arbitrary HTTP tools can be queried automatically.
- Automatic retry is not available for inconclusive outcomes.
- The system cannot guarantee exactly-once behavior for an external side effect without cooperation from the downstream system.
- Hash-chain integrity is tamper-evident, not an immutable external ledger.
