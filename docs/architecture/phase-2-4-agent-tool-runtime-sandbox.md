# Phase 2.4: Agent Tool Runtime + Sandbox

## Goal

Introduce a governed tool plane around AgentRun. A tool must be registered, explicitly granted to an Agent, validated against a JSON Schema, authorized against a live parent run, optionally approved by a human, and executed by a dedicated worker. Every call has an idempotency key, input/output hashes, lifecycle events and audit records.

> This document began as the Phase 2.4 architecture baseline. The implementation has since advanced through tool calling, runtime reliability, recovery, and security phases. Use [Current System Status](../engineering/current-system-status.md) for the merged mainline maturity of each capability.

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

## Current mainline behavior and limitations

- Business HTTP routes under `/api/v1` now require signed bearer-token authentication and enforce organization scope and route permissions. Resource-level authorization remains partial; see [Phase A API authentication](../security/api-authentication-phase-a.md).
- OpenAI-compatible provider function calling is implemented in the later Phase 2.4.1 slice. Provider-discovered tools are projected from enabled registry entries and Agent grants, then dispatched through the existing Tool Runtime. The initial orchestration is sequential and bounded; see [Tool Calling Integration](phase-2-4-1-tool-calling-integration.md).
- Tool execution and recovery have advanced beyond the initial registry slice. Worker leases/fencing, unknown-outcome handling, evidence-based operator recovery, immutable output-contract snapshots, and replay safeguards are documented in [Phase 2.4.2](phase-2-4-2-runtime-reliability-security.md), [Phase 2.4.3](phase-2-4-3-tool-recovery-operator-intervention.md), and [Phase 2.4.3.1](phase-2-4-3-1-recovery-verification-replay-safety.md).
- The current mainline executor set remains limited to the calculator and experimental Python sandbox. Do not infer browser, shell, filesystem, network, or arbitrary external-side-effect integrations from the generic Tool interface.
- Tool-call approval remains separate from the parent AgentRun approval.
- The sandbox is constrained container execution, not per-invocation microVM isolation or a hardened hostile-code boundary. Keep Python disabled by default and do not use it for untrusted multi-tenant code.
- Per-run worker delegation revocation is enforced on the current Agent/Tool execution and recovery replay paths. Global subject/session/token revocation and per-invocation Sandbox identity isolation are being developed in [Draft PR #23](https://github.com/ZXQ1227/orgos/pull/23) and are not part of mainline until merged and verified.
- The non-local deployment guard remains enabled. Do not expose the API or sandbox to untrusted networks or users.

## Migration and verification

The initial Tool Runtime migration was `0006_agent_tool_runtime`; subsequent migrations extend execution, approval, reliability, recovery, and security state. CI validates migration upgrade/schema parity, Python tests, web production build, Compose configuration, and the local service smoke test. A successful CI run is required before merge.
