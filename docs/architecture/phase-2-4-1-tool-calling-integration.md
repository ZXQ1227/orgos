# Phase 2.4.1: Tool Calling Integration

> **Mainline status:** This phase is implemented on the merged main branch. The detailed sections below preserve the original design, constraints, implementation slices, and acceptance criteria. For the current maturity and remaining limitations, see [Current System Status](../engineering/current-system-status.md).

## Goal

Connect model-selected function calls to the existing Phase 2.4 Tool Runtime without moving authorization or execution into the provider adapter.

The model proposes a call. OrgOS decides whether the call is available, validates it, creates the durable AgentToolCall, obtains approval when required, and lets the existing Tool Worker execute it. The result is returned to the model as an untrusted observation. The model may then answer or request another tool.

> This phase is implemented on the merged mainline. The sections below describe the design contract and implementation slices; for the current maturity and remaining limitations, see [Current System Status](../engineering/current-system-status.md).

## Non-goals

- Do not replace Tool Registry, AgentToolGrant, Tool Policy, Tool Worker, or Sandbox.
- Do not let the provider call tools directly or access the database.
- Do not expose arbitrary Python, shell, browser, filesystem, or network access by default.
- Do not enable parallel tool execution in the initial sequential orchestration.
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

## Current implementation boundary

- OpenAI-compatible provider function calling is implemented and routed through the existing Tool Runtime.
- Tool discovery intersects enabled registry definitions with the exact Agent's enabled grants and only exposes registered executors supported by the runtime.
- Tool calls are sequential and bounded. The provider cannot choose an arbitrary tool outside the projected allow-list.
- Tool inputs and outputs are validated against schemas and bounded in size. Approval, worker execution, audit, idempotency, and recovery remain server-side responsibilities.
- The current executor set is limited to the calculator and experimental Python sandbox. Do not infer browser, shell, filesystem, network, or general-purpose external side-effect adapters from the provider function-calling interface.
- The Python sandbox is experimental, disabled by default, and not a hardened hostile-code or production multi-tenant boundary.
- The non-local deployment guard remains enabled; see [Current System Status](../engineering/current-system-status.md).

## Implementation and verification

The provider protocol, Agent-scoped tool projection, durable orchestration, and UI/E2E slices are implemented on mainline. CI covers Python tests, migrations, web build, and Compose smoke. Live-provider tests remain credential-gated and skipped when the required credentials are absent.

See [Phase 2.4.2 Runtime Reliability & Security](phase-2-4-2-runtime-reliability-security.md), [Phase 2.4.3 Recovery](phase-2-4-3-tool-runtime-recovery-operator-intervention.md), and [Phase 2.4.3.1 Replay Safety](phase-2-4-3-1-recovery-verification-replay-safety.md) for subsequent runtime guarantees.
