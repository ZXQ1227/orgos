# OrgOS

> **The Operating System for Autonomous AI Organizations.**

OrgOS is an **autonomous organization runtime** for building, operating, and governing AI-native organizations. It gives developers the organizational model and execution infrastructure to turn goals into accountable work: define departments and roles, register agents, plan and dispatch tasks, execute through governed tools, and inspect every important decision and outcome.

OrgOS is designed around a simple idea: **an AI organization needs more than agents and workflows. It needs structure, accountability, execution controls, and a reliable way to handle failure.**

- **Current product:** Autonomous Organization Runtime
- **Long-term vision:** Self-Evolving AI Organization
- **User-facing form:** AI Company OS — a workspace where people can create and operate AI teams around goals.

## Why OrgOS?

Agent frameworks help individual agents reason and use tools. Workflow engines coordinate predefined steps. But an autonomous organization needs to answer a wider set of questions:

- Who is responsible for a goal, task, or decision?
- Which department, role, and agent should own the work?
- How are tasks decomposed, assigned, sequenced, and monitored?
- Which tools may an agent use, under what risk policy and approval?
- What happens when a worker crashes or an external action has an uncertain outcome?
- Can operators inspect, intervene, revoke authority, and understand what happened?

OrgOS brings these concerns into one runtime. It treats organization structure, work state, agent execution, tool permissions, approvals, audit history, and recovery as connected parts of the same system.

## How it works

The runtime connects organizational intent to governed execution:

```text
Goal
  -> Organization / Department / Role
  -> Agent assignment
  -> Planning / Task graph / Dependencies
  -> Dispatch
  -> Agent execution
  -> Tool discovery / Grant / Approval
  -> Tool execution
  -> Deliverable / Audit / Evaluation
  -> Operator review and recovery when needed
```

1. **Define the organization.** Create an organization, departments, roles, and agent instances.
2. **Turn goals into work.** Represent goals as tasks with ownership, dependencies, and explicit lifecycle state.
3. **Dispatch and execute.** Coordinate eligible agents and run durable executions through provider adapters and workers.
4. **Govern capabilities.** Expose only enabled tools granted to an agent. Enforce risk policy, human approval, execution budgets, and audit records.
5. **Recover deliberately.** Treat uncertain tool outcomes as unknown, preserve the original ToolCall and idempotency identity, and require appropriate evidence before resolution or replay.

## Core capabilities

| Capability | What it provides | Current maturity |
|---|---|---|
| Organizational model | Organization, department, role, and agent registry | Implemented |
| Goal and work management | Goal, task, dependency graph, lifecycle state, and audit records | Implemented |
| Planning and dispatch | Planning/approval and agent assignment workflows | Implemented |
| Agent Runtime | Durable runs, provider adapters, worker execution, approvals, events, and deliverables | Implemented |
| Tool Runtime | Tool registry, agent grants, schema validation, provider tool-calling loop, approvals, and dedicated workers | Implemented |
| Runtime governance | Organization pause, active-run limits, run budgets, approvals, and operator controls | Implemented |
| Recovery | Unknown-outcome handling, evidence, operator decisions, replay safeguards, and audit history | Implemented; downstream guarantees are adapter-specific |
| API identity and tenant scope | Signed bearer-token authentication and organization/route authorization for business APIs | Enforced (HTTP); resource-level coverage remains partial |
| Worker identity | Signed run-scoped delegation and per-run revocation checks across Agent/Tool execution and current recovery replay paths | Enforced (run-scoped) |
| Python sandbox | Constrained container execution with network isolation and resource limits | Experimental; disabled by default |

## Governance and security boundaries

Governance is part of the execution path, not a dashboard layered on afterward.

- Business API routes under `/api/v1` require a signed bearer token from a trusted identity issuer. OrgOS validates tokens; it does not mint access tokens.
- Organization scope and route permissions are checked centrally. Resource-level authorization coverage is still partial and continues to be expanded.
- Agent and Tool workers use signed, run-scoped identity delegation. Per-run revocation blocks queued execution and the current recovery replay path.
- High-risk operations use explicit approval and audit records.
- Ambiguous non-idempotent outcomes are not automatically replayed. Exactly-once external side effects are not claimed unless a specific downstream system enforces the same idempotency identity and that guarantee is verified.
- The Python sandbox is **not** a hardened boundary for hostile code or production multi-tenant isolation. Do not run untrusted code in it, mount secrets into it, or expose it to untrusted users or networks.

**Deployment status:** the non-local deployment guard remains in place. Run OrgOS only in a trusted local development/test environment until the remaining identity, resource-authorization, recovery, and sandbox boundaries are closed and independently verified.

See [Current System Status](docs/engineering/current-system-status.md), [Engineering Standards](docs/engineering/engineering-standards-v1.md), and the [API authentication contract](docs/security/api-authentication-phase-a.md).

## Architecture at a glance

- **API:** FastAPI business API and authorization boundary.
- **Console:** Next.js operator workbench for organization, planning, execution, tools, and recovery.
- **Persistence:** PostgreSQL business state, execution state, audit history, and Alembic migrations.
- **Workers:** Separate Agent and Tool workers with durable leases and execution ownership checks.
- **Providers:** OpenAI-compatible provider integration and deterministic local mock provider for tests.
- **Sandbox:** Optional Python execution service behind the Tool Runtime, private Unix socket, and explicit feature gates.
- **Local infrastructure:** Docker Compose, PostgreSQL, Redis, and MinIO.

The system keeps business state authoritative in PostgreSQL. Agent and Tool execution are mediated by server-side runtime services; agents and model providers do not receive direct database or unrestricted infrastructure access.

## Quick start

Requirements: Docker Compose, Python 3.12, and Node.js 20 for local web development.

```bash
cp .env.example .env
docker compose up -d --build
```

- API: http://localhost:8000
- OpenAPI: http://localhost:8000/docs
- Web console: from `apps/web`, run `npm install && npm run dev`

All business API requests require a valid access token. Configure `API_ACCESS_TOKEN_SECRET` in `.env` and use a short-lived token issued by a trusted identity service. The web console accepts the token through its shared API identity control.

## Useful API sequence

The following sequence illustrates the organization-to-work setup flow. Protected operations require the corresponding token scopes and permissions.

1. `POST /api/v1/organizations`
2. `POST /api/v1/organizations/{id}/departments`
3. `POST /api/v1/organizations/{id}/roles`
4. `POST /api/v1/organizations/{id}/agents`
5. `POST /api/v1/organizations/{id}/goals`
6. `POST /api/v1/organizations/{id}/tasks`
7. Add task dependencies, plan/dispatch work, and transition tasks through the domain lifecycle.
8. Create and inspect execution runs, approvals, events, and deliverables.
9. Register tools, grant them to agents, and inspect tool calls and recovery cases.

## Development

```bash
pip install -e '.[dev]'
ruff check .
alembic upgrade head
alembic check
pytest
```

The GitHub Actions CI pipeline also builds the web console and runs a Docker Compose smoke test. See [CI workflow](.github/workflows/ci.yml).

## Project status and roadmap

### Current mainline

The current `main` branch includes the organization core, planning and dispatch workflows, Agent Runtime, Tool Runtime with provider tool calling, execution governance, operator recovery, HTTP API authentication/tenant authorization, and run-scoped worker identity delegation.

The latest mainline verification recorded in this repository is CI run **#494** for PR #21: Ruff, Alembic upgrade/check, 132 Python tests passed (2 skipped), Web build, and Compose Smoke. See [Current System Status](docs/engineering/current-system-status.md) for the exact verified baseline and limitations.

### In progress: Phase A.3 security closure

[Draft PR #23](https://github.com/ZXQ1227/orgos/pull/23) advances global identity revocation, sandbox invocation identity isolation, recovery authorization, cross-tenant tests, and worker-crash recovery. Its latest reported CI run **#622** passed (154 tests passed, 2 skipped, including signed Sandbox and worker-crash E2E coverage).

**This work is not merged into `main`.** Remaining acceptance work includes additional API-authenticated cross-tenant coverage, deterministic revocation races at real execution boundaries, downstream side-effect evidence tests, and independent security review. Do not treat the PR as a production-readiness claim.

### Long-term direction

OrgOS aims to evolve from an organization runtime into a self-evolving AI organization: learning from evaluated execution, proposing better skills and operating procedures, and improving agent/team configuration through governed review and release. This is a product vision, not a claim that autonomous self-modification is currently delivered.

## Documentation

- [Current system status and security boundaries](docs/engineering/current-system-status.md)
- [Engineering Standards v1](docs/engineering/engineering-standards-v1.md)
- [Agent, Role & Skill specification](docs/architecture/agent-role-skill-spec.md)
- [Agent Execution Runtime](docs/architecture/phase-2-3-agent-execution-runtime.md)
- [Execution Console and Runtime Governance](docs/architecture/phase-2-3-1-execution-control-plane.md)
- [Agent Tool Runtime and Sandbox](docs/architecture/phase-2-4-agent-tool-runtime-sandbox.md)
- [Tool Calling Integration](docs/architecture/phase-2-4-1-tool-calling-integration.md)
- [Runtime Reliability and Security](docs/architecture/phase-2-4-2-runtime-reliability-security.md)
- [Tool Recovery and Operator Intervention](docs/architecture/phase-2-4-3-tool-recovery-operator-intervention.md)
- [Recovery Verification and Replay Safety](docs/architecture/phase-2-4-3-1-recovery-verification-replay-safety.md)
- [API Authentication and Tenant Authorization](docs/security/api-authentication-phase-a.md)
- [Worker Identity Delegation](docs/security/worker-identity-delegation.md)
- [Phase A.2 Execution-Time Authorization and Revocation](docs/security/execution-time-authorization-phase-a2.md)

---

**Infrastructure makes agents executable. Runtime makes organizations operational. Intelligence makes organizations better.**
