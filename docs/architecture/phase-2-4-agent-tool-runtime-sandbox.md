# Phase 2.4: Agent Tool Runtime + Sandbox

## Goal

Introduce a governed tool plane around AgentRun. A tool must be registered, explicitly granted to an Agent, validated against a JSON Schema, authorized against a live parent run, optionally approved by a human, and executed by a dedicated worker. Every call has an idempotency key, input/output hashes, lifecycle events and audit records.

## Architecture

```text
AgentRun (running)
  -> Tool Registry
  -> Agent Tool Grant
  -> JSON Schema + size validation
  -> AgentToolCall (queued | awaiting_approval)
  -> Human approval when required
  -> Tool Worker
      -> in-process deterministic tool
      -> private Unix socket -> isolated sandbox container
  -> result + hashes + audit event + AgentRun event
```

The API and tool worker share PostgreSQL as the source of truth. The sandbox is not exposed on a TCP port. API and tool worker communicate with it over a named-volume Unix socket.

## Registry entries

| Tool | Risk | Approval | Initial state | Executor |
|---|---|---|---|---|
| `calculator` | low | no | enabled | restricted arithmetic AST |
| `python_sandbox` | high | yes | disabled | isolated sandbox container |

A tool's registry enabled flag and an Agent's grant are separate controls. Disabling a tool or revoking a grant prevents queued calls from executing because the worker rechecks both immediately before execution.

## API

- `GET /api/v1/organizations/{org}/tool-registry`
- `PUT /api/v1/organizations/{org}/tool-registry/{code}/enabled`
- `GET /api/v1/organizations/{org}/agents/{agent}/tool-grants`
- `POST /api/v1/organizations/{org}/agents/{agent}/tool-grants`
- `POST /api/v1/organizations/{org}/execution-runs/{run}/tool-calls`
- `GET /api/v1/organizations/{org}/execution-runs/{run}/tool-calls`
- `POST /api/v1/organizations/{org}/tool-calls/{call}/approval`

## Sandbox containment

The sandbox service is configured with:

- no Docker network namespace connectivity (`network_mode: none`)
- no published TCP ports; private Unix socket only
- non-root UID 65532
- read-only container root filesystem
- all Linux capabilities dropped
- `no-new-privileges`
- Docker memory 192 MiB, CPU quota 0.5 core and 32 process limit
- 32 MiB no-exec /tmp tmpfs
- per-process limits: 5-second wall timeout, 3 CPU seconds, 128 MiB address space, 16 processes, 32 file descriptors
- 20 KB source input and 32 KB per stdout/stderr stream
- process-group cleanup after execution

### Important threat-model limitation

This is a constrained execution container, **not a hardened adversarial-code sandbox**. Python code can still exercise the Linux kernel attack surface and may exploit container-runtime or kernel vulnerabilities. Do not run code from untrusted users, do not mount secrets or host paths into this service, and do not expose the API to the public internet. For hostile multi-tenant code, use a dedicated microVM boundary (e.g. Firecracker/Kata) with per-invocation disposable instances, seccomp/AppArmor policy, egress controls and independent security review.

Arbitrary Python is disabled by default at both the database registry and server configuration layers.

To enable the experimental Python tool on a trusted local machine only:

1. Set `SANDBOX_PYTHON_ENABLED=true` in `.env`.
2. Restart API and tool-worker.
3. Enable `python_sandbox` in the tool registry through the API or Tool Console.
4. Grant it explicitly to a specific Agent.
5. Approve each invocation.

## Current limitations

- Authentication and tenant authorization are not implemented; actor identity is the local development placeholder.
- OpenAI-compatible provider function-calling loop is not yet connected to this registry. The API and Tool Console currently support controlled invocation and integration testing; autonomous model-selected tool calls are a follow-on step.
- Only calculator and experimental Python sandbox have executors. No browser, filesystem workspace, shell, network, database mutation or external side-effect tools are registered.
- Tool-call approval is a separate approval from the parent AgentRun approval.
- The current sandbox is single-service process isolation, not per-call microVM isolation.
- No tool-call cancellation endpoint or durable tool-call lease recovery yet.

## Migration and verification

Migration: `0006_agent_tool_runtime`.

CI validates migration upgrade/schema parity, Python tests, web production build, Compose config, and starts the sandbox plus API and workers. A successful CI run is required before merge.
