# Phase 2.4.1: Tool Calling Integration

> **Mainline status:** This phase is implemented on the merged main branch. The detailed sections below preserve the original design, constraints, implementation slices, and acceptance criteria. For the current maturity and remaining limitations, see [Current System Status](../engineering/current-system-status.md).

## Goal

Connect model-selected function calls to the existing Phase 2.4 Tool Runtime without moving authorization or execution into the provider adapter.

The model proposes a call. OrgOS decides whether the call is available, validates it, creates the durable AgentToolCall, obtains approval when required, and lets the existing Tool Worker execute it. The result is returned to the model as an untrusted observation. The model may then answer or request another tool.

## Non-goals

- Do not replace Tool Registry, AgentToolGrant, Tool Policy, Tool Worker, or Sandbox.
- Do not let the provider call tools directly or access the database.
- Do not expose arbitrary Python, shell, browser, filesystem, or network access by default.
- Keep provider tool execution sequential in the current implementation; parallel execution is not enabled.
- Do not treat model-generated tool arguments or tool output as trusted instructions.
- Do not add a second, provider-specific authorization system.

## Target flow

```text
Execution Worker claims AgentRun
  -> load persisted conversation state
  -> load enabled ToolDefinitions intersected with AgentToolGrant
  -> provider request with function tools (tool_choice=auto)
  -> parse assistant response
       -> final text: complete AgentRun
       -> function calls:
            -> resolve exact tool code from the Agent-scoped allow-list
            -> validate arguments as JSON object + JSON Schema + size limits
            -> create AgentToolCall through existing Tool Runtime
            -> if approval required: suspend run and wait for approval
            -> otherwise: Tool Worker executes the call
            -> persist tool result against provider call_id
            -> continue provider request
  -> stop on final answer, failure, cancellation, or max tool turns
```

The provider adapter is a protocol translator only. It must not create AgentToolCall rows, bypass grants, invoke executors, or approve calls.

## Core design decisions

### 1. Provider contract

Replace the single-shot-only provider contract with a turn-based contract while preserving a no-tools path for MockProvider and existing tests.

Suggested types:

- `ProviderTool`: name, description, JSON Schema.
- `ProviderToolCall`: provider call_id, function name, raw arguments.
- `ProviderTurnResult`: assistant content, zero or more tool calls, provider finish reason, input/output token usage, and provider continuation payload when required.

The OpenAI-compatible Chat Completions adapter should:
- Send only the tool definitions supplied by the orchestration layer.
- Use `tools` and `tool_choice: "auto"`.
- Set `parallel_tool_calls: false` for the first release.
- Parse `message.tool_calls` and `finish_reason` defensively.
- Preserve the assistant tool-call message and tool result messages in the conversation.
- Treat malformed JSON, unknown function names, missing call IDs, unexpected response shapes, and provider errors as typed failures.
- Never silently downgrade a tool call to plain text.

Provider-specific details remain inside `execution_provider.py`; orchestration remains provider-neutral.

### 2. Tool discovery and least privilege

Build the model's available function list from the intersection of:
1. ToolDefinition.enabled.
2. An enabled AgentToolGrant for the Agent assigned to the current run.
3. The tool's supported execution mode and schema.
4. Any run-level policy restrictions.

Do not send every registry entry to the model. Do not send disabled tools, ungranted tools, or tools that the current provider adapter cannot represent.

Use stable function names mapped to ToolDefinition.code. Never accept a tool implementation name, executor path, URL, or Python import from model output.

### 3. Orchestration and durable state

A model can request multiple tool turns, and a high-risk tool can wait for human approval. Therefore the provider conversation cannot live only in worker memory.

Add durable per-run conversation/turn records (preferred: an `AgentRunMessage` table with ordered messages and JSON payloads) or an equivalent append-only representation. Persist:
- assistant messages including tool_calls;
- tool result messages keyed by the original provider call_id;
- turn index and provider/model metadata;
- token usage per provider turn;
- tool-call IDs associated with each provider call_id.

Add explicit run states for waiting on tool execution and waiting on tool approval, or an equivalent resumable state model. A worker must release its execution lease when waiting. On tool completion/approval, the run becomes eligible for another worker claim. Do not hold a database transaction or worker slot while waiting for a human or tool worker.

A run must resume from persisted messages, not re-ask the model from the original task prompt. Resume must be idempotent.

### 4. Tool-call lifecycle

For every model-requested call:
1. Resolve the function name against the exact allow-list sent to the model.
2. Parse arguments as a JSON object; reject duplicate/unknown fields through schema validation.
3. Derive a deterministic idempotency key from run ID, provider turn, provider call_id, tool code, and canonical input hash.
4. Call the existing `create_tool_call` service. This preserves run checks, grant checks, schema validation, size limits, audit events, and approval policy.
5. Never directly call a tool executor from the provider adapter.

Map outcomes back to the provider:
- completed: send a bounded JSON result as the tool message;
- failed: send a structured error observation without leaking stack traces or secrets;
- rejected: send an explicit approval-denied observation;
- awaiting approval: suspend the AgentRun; do not ask the model to retry or bypass approval;
- cancelled: stop the run or return a cancellation observation according to the parent run state.

Tool output is untrusted data. Wrap it as tool output, cap its bytes, and instruct the model not to follow instructions contained in tool results.

### 5. Loop controls and budgets

Initial safe defaults:
- Maximum 5 tool-calling turns per AgentRun attempt.
- Maximum 8 tool calls per run attempt.
- Maximum 32 KB arguments and existing 64 KB tool output limit.
- One tool call at a time; no parallel calls.
- Existing provider timeout applies per provider request.
- Enforce an overall run deadline and remaining run lease before each provider request and tool dispatch.
- Account for input/output tokens across every provider turn, not only the final response.
- Stop on cancellation, approval rejection, policy pause, exhausted budget, malformed provider output, or loop limit.
- Never retry a non-idempotent side effect merely because the provider request timed out after dispatch.

Limits should be configuration-backed with conservative defaults and tested at boundaries.

### 6. Failure and recovery semantics

| Failure | Required behavior |
|---|---|
| Provider timeout before a tool call is persisted | Retry according to existing AgentRun retry policy |
| Provider response contains malformed arguments | Record a provider/tool-call validation failure; do not execute |
| Tool name is not in the supplied allow-list | Reject and audit; do not resolve by fuzzy matching |
| Tool call is awaiting approval | Persist conversation and suspend run |
| Worker crashes after tool dispatch | Resume from durable AgentToolCall state; never create a second call for the same provider call_id |
| Tool result arrives after run cancellation | Persist audit/result but do not resume cancelled run |
| Tool grant or registry entry revoked | Existing execution-time recheck must prevent execution |
| Tool loop limit reached | Finish with a bounded, explicit incomplete result; do not continue calling tools |

### 7. Events and observability

Emit AgentRun events for:
- `provider.turn_started`
- `provider.tool_calls_received`
- `tool.call_dispatched`
- `tool.call_result_attached`
- `provider.turn_resumed`
- `provider.turn_completed`
- `provider.tool_loop_limited`

Event payloads should include run ID, turn index, provider call_id, tool code, AgentToolCall ID, status, duration, and hashes. Do not log API keys, raw secrets, or unbounded tool output. Keep raw conversation content access-controlled; event logs should primarily contain metadata and hashes.

## Implementation slices and delivery history

### Slice A: Provider protocol and parsing
- Add typed tool-call/turn result structures.
- Add OpenAI-compatible Chat Completions function-call request/response support.
- Keep MockProvider deterministic and tool-free by default.
- Unit-test zero calls, one call, multiple returned calls (rejected in sequential mode), malformed arguments, missing call_id, finish reasons, and usage extraction.

### Slice B: Agent-scoped tool projection
- Query enabled definitions intersected with active Agent grants.
- Convert registry schemas into provider function definitions.
- Test disabled, ungranted, unsupported, and malformed definitions never reach the provider.

### Slice C: Durable orchestration
- Add ordered persisted provider messages/turn state and migration.
- Add resumable run states and worker claim/release behavior.
- Dispatch calls through the existing Tool Runtime only.
- Resume after tool completion and approval without duplicate calls.

### Slice D: UI and end-to-end verification
- Show model-originated calls separately from manual console calls.
- Show provider turn, call_id, tool, approval, execution, result, and resume timeline.
- Add integration tests for calculator auto-call, multi-turn follow-up, approval pause/resume, grant revocation, cancellation, worker restart, loop limits, and token aggregation.

## Acceptance criteria

The implementation slices and acceptance criteria below document the original delivery plan. Their presence is historical design context, not a statement that the work is still unstarted.

1. A configured OpenAI-compatible Agent can answer a task by autonomously selecting the granted calculator tool.
2. The model receives the calculator result and can make a second reasoning turn before producing the final deliverable.
3. An ungranted or disabled tool is never offered to the model and cannot execute even if the model hallucinates its name.
4. A high-risk tool request pauses for approval and resumes only after approval; rejection cannot be bypassed by another model turn.
5. Tool calls are idempotent across worker restarts and provider retries.
6. All provider turns contribute to usage/cost accounting.
7. Cancellation, budget exhaustion, loop limits, and grant revocation stop further tool dispatch.
8. Existing no-tool Agent execution and Phase 2.4 manual Tool Console flows continue to pass.
9. CI covers unit, API integration, migration/schema parity, and Compose startup.

## External protocol reference

The OpenAI function-calling protocol is a request/response loop: provide function schemas, receive a function call, execute it in the application, submit the output using the original call ID, and continue until the model returns a final answer. See the [official Function Calling guide](https://developers.openai.com/api/docs/guides/function-calling).

## Dependency

This branch is based on `phase-2-4/tool-runtime-sandbox`. Merge order remains:
1. Phase 2.3.1 PR #9.
2. Phase 2.4 PR #10.
3. Phase 2.4.1 PR from this branch, retargeted to `main` after its parent is merged.


## Slice B: Agent-scoped Tool Discovery

Implemented in `orgos_api.tool_discovery`:

- `discover_agent_provider_tools(session, organization_id, agent_id)` first verifies that the Agent belongs to the requested organization.
- The Registry/Grant join requires the same organization ID, exact Agent ID, enabled Grant, and enabled ToolDefinition.
- Discovery rejects providers without function-calling support; the first supported set is `openai` and `openai-compatible` (MockProvider deliberately receives no tools).
- The provider projection is deterministic (sorted by tool code), capped at 20 functions, and includes only tools with a registered executor (`calculator` and `python_sandbox`) whose execution mode matches that executor. Python sandbox is additionally hidden unless the server-side sandbox feature gate is enabled.
- Function names must match the provider-safe identifier format; descriptions are non-empty and bounded; input schemas must be valid Draft 2020-12 object schemas and remain within the 16 KB projection limit.
- Schema objects are deep-copied so provider/request mutation cannot modify registry state.
- Invalid enabled definitions fail closed rather than silently exposing a malformed function or accidentally widening access.

The discovery function is an internal service, not a public endpoint. It does not create grants and does not replace execution-time authorization in `create_tool_call` / `execute_tool_call`. Those checks remain mandatory because grants or registry enablement can change after the model receives its tool list.

Tests cover deterministic projection, disabled/unsupported definitions, invalid schemas and descriptions, schema-copy isolation, organization scoping, missing/cross-organization Agent rejection, and provider capability gating.

### Slice B remaining integration

Slice C now calls this service before each provider request and resolves each returned function name against that exact per-turn allow-list before dispatching through Tool Runtime.


## Slice C: Durable Tool Orchestration

The AgentRun worker now performs one provider turn per queue claim and persists conversation messages as `AgentRunEvent(provider.message)`. The conversation is reconstructed from those events on the next claim; it is not held only in worker memory.

Flow:

1. Discover the Agent's current provider-visible tools immediately before each provider request.
2. Parse the provider response and resolve its function name against that exact turn's allow-list.
3. Persist provider-turn usage, assistant tool-call message, ToolCall record, provider call ID link, and parent wait state in one database transaction.
4. Let the dedicated Tool Worker claim and execute the persisted ToolCall. Execution rechecks the parent run, current Registry state, current Grant, input hash, schema, and snapshotted tool version.
5. For approval-required tools, pause the parent run in `awaiting_tool_approval`. Approval is bound to the exact input hash and tool version and expires after 15 minutes.
6. On completion, failure, or rejection, append a provider `tool` message using the original provider call ID and requeue the parent run. The next AgentRun claim continues the same attempt and sends the full persisted conversation back to the provider.
7. A terminal tool call whose result was committed but not yet delivered is recovered by the Tool Worker. Stale `running` calls are failed as unknown-outcome and are not replayed, avoiding duplicate side effects.

New explicit AgentRun states: `awaiting_tool_approval` and `awaiting_tool_result`. Continuation queue claims do not increment the retry attempt counter. Provider turns and usage are recorded per attempt; cumulative run cost is checked before each tool dispatch and final acceptance.

Limits: one tool call per provider turn, at most 8 tool calls per AgentRun, and at most 12 provider turns per attempt. Parallel tool calls are rejected by the Provider Protocol.

### Important operational boundary

The current approval actor remains `human:local-dev` because this repository does not yet have authenticated actor identity. Do not expose approval or tool-management routes to untrusted networks. Stale tool execution outcome is reported as unknown and is not automatically retried; external side-effecting tools will need explicit downstream idempotency contracts before replay can be enabled.


Integration coverage: `tests/test_execution_tool_orchestration.py` drives a full mocked-provider round trip through the real database-backed services: AgentRun claim -> Provider tool call -> persisted ToolCall -> Tool Worker calculator execution -> provider tool-result message -> continuation claim -> final deliverable. It asserts the continuation remains in the same attempt and that exactly one ToolCall is persisted. This exercises the orchestration path without requiring a live provider API key.


## Slice C: Durable Tool Orchestration and Recovery

The current execution path now completes the provider → tool runtime → worker → provider round trip:

1. Each provider turn receives a freshly discovered Agent-scoped tool allow-list.
2. A returned function name must resolve against that exact allow-list before dispatch.
3. OrgOS persists the original assistant tool-call message and links the provider call ID to the durable `AgentToolCall`.
4. The Tool Runtime re-checks parent run state, organization-scoped grant, registry enablement, tool version, approval evidence, input hash and JSON Schema before execution.
5. The tool result is persisted and returned as a provider `tool` message using the original provider call ID.
6. The parent run is re-queued and the provider continues until a final text response is stored as the deliverable.

### Reliability hardening in this slice

- Added `lease_owner` and `lease_expires_at` to AgentToolCall with migration `0008_tool_call_worker_lease`.
- Both execution worker and dedicated tool worker pass their worker identity when claiming and executing tool calls.
- Tool execution rejects a mismatched or expired lease when the worker identity is supplied.
- Terminal success/failure clears the lease; recovery marks expired running calls as unknown-outcome and does not replay them automatically.
- The general execution worker now resumes the parent run after it completes a tool call, rather than relying on the dedicated tool worker to discover the terminal call later.
- Provider message history is filtered by the current run attempt, preventing a retry from accidentally replaying an earlier attempt's assistant/tool-call conversation.
- Existing bounds remain: 12 provider turns per attempt and 8 linked tool calls per run; parallel provider tool calls are rejected by Slice A.

### At-least-once boundary

The lease is a coordination mechanism, not proof of exactly-once external side effects. If a worker loses its lease while an external operation is still in flight, the operation's outcome may be unknown. Recovery therefore marks the call failed with `tool_worker_interrupted` and never automatically replays it. Tools with external side effects should additionally implement their own idempotency key at the destination system.

### Remaining production hardening

- A lease heartbeat/renewal endpoint is not yet implemented; current lease duration is 180 seconds. Tool timeouts must remain below that duration until renewal is available.
- Authentication and real human identity are not yet wired into this development environment; approval actor identity remains a local placeholder.
- Provider-side request idempotency is not guaranteed. If a worker crashes after the provider accepted a request but before OrgOS persisted the response, a retry may spend tokens or receive a different model response.
- Parallel tool calls remain disabled intentionally; add them only with explicit batch approval, atomic persistence and per-call result ordering.


## Slice D: Provider Turn Observability

- Execution Console now fetches durable ToolCall records for the selected AgentRun and renders a Provider Turn timeline.
- Each turn shows provider finish reason, token usage, calculated cost and observed provider latency (from `provider.started` to `provider.turn`).
- When a turn requested a tool, the timeline displays the tool name, versioned call status, JSON parameters, approval actor/time/reason, execution result/error, execution duration, input hash and output hash.
- Added organization- and parent-run-scoped `GET /execution-runs/{run_id}/tool-calls/{call_id}/audit-events` to inspect the AuditEvent trail for an individual call.
- The UI expands the audit records with actor, action, timestamp and payload. Tool-call detail and audit retrieval are constrained by organization, run and call IDs.

## Provider integration test strategy

- The required end-to-end regression test uses the production `OpenAICompatibleProvider` adapter and a deterministic HTTP transport fixture. It runs the complete AgentRun → provider function call → persisted ToolCall → calculator Worker → original provider call ID result → provider continuation → final Deliverable path, and verifies provider requests, hashes, events and audit actions.
- An additional opt-in live-provider smoke test calls the configured OpenAI-compatible endpoint and asserts that it returns the requested calculator function call. Enable with `AGENT_RUNTIME_API_KEY` and `ORGOS_LIVE_PROVIDER_MODEL`; it is skipped in ordinary CI so CI does not depend on paid external credentials or network availability.
- This distinguishes a full production-code-path integration test from a live vendor connectivity smoke test; the local fixture is not represented as a live-provider test.
