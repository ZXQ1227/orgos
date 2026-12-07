# OrgOS

<div align="center">

### The Operating System for Autonomous AI Organizations

**Turn organizational goals into governed, accountable work.**

OrgOS is an open-source runtime for building and operating AI-native organizations. It connects the pieces that are usually scattered across agent frameworks, workflow engines, task boards, and admin tools: organization structure, agent capabilities, planning, execution, tool permissions, human oversight, auditability, and recovery.

**Give AI agents a way to work together as an organization, not just as isolated assistants.**

[Architecture](#how-orgos-works) · [Capabilities](#what-orgos-provides) · [Quick Start](#quick-start) · [Roadmap](#project-status)

</div>

## Install OrgOS on macOS

Download the latest **OrgOS.dmg** from [GitHub Releases](https://github.com/ZXQ1227/orgos/releases), open it, and drag **OrgOS.app** into Applications.

1. Install and start [Docker Desktop](https://www.docker.com/products/docker-desktop/) if it is not already installed.
2. Open OrgOS.app. The launcher checks Docker and guides you through optional AI provider settings.
3. Select **Start OrgOS**. The first launch builds the local services and can take several minutes.
4. The launcher opens the workbench at http://127.0.0.1:3000.

The macOS app bundles the matching OrgOS runtime source, so users do not need Git, Python, Node.js or a terminal. Docker Desktop is currently required to run the local database, API, worker and sandbox containers. The launcher creates a private local `.env` file with generated database and approval secrets, starts the Compose stack, and opens the workbench. Model configuration is optional and can be added later. The initial CI-built app is ad-hoc signed but not notarized with an Apple Developer ID; macOS may require Control-click → Open on first launch. A signed and notarized public release is a separate release-engineering step.

---

## See OrgOS in action

OrgOS is more than an agent framework: it is a workspace for defining an organization, turning goals into approved plans, assigning work to capable agents, and supervising execution.

![OrgOS company workspace preview](docs/assets/orgos-console-preview.svg)

<sub>Illustrative interface preview based on the current console. Company name, task names, and metrics are sample data, not a live system screenshot.</sub>

**Explore the product**
- [Run the two-Agent end-to-end demo](docs/demo/two-agent-product-launch.md): goal → plan → approval → dispatch → execution → deliverables.
- [Explore the visual system architecture](docs/architecture/orgos-visual-architecture.md).
- [Open the Web Console source](apps/web/app).

## Why OrgOS?

An AI agent can reason and call tools. A workflow can coordinate a sequence of steps. But neither, by itself, is an organization.

When AI systems take on larger goals, operational questions quickly appear:

- **Structure:** Which departments, roles, and agents make up the organization?
- **Ownership:** Who is responsible for a goal, task, decision, or deliverable?
- **Coordination:** How should work be decomposed, assigned, sequenced, and monitored?
- **Authority:** Which tools can an agent use, within what scope, budget, and risk policy?
- **Oversight:** Where are approval, intervention, and audit required?
- **Reliability:** What happens when a worker crashes or an external action has an uncertain outcome?
- **Learning:** How can evaluated outcomes improve future skills, procedures, and team configuration?

OrgOS treats these as connected runtime responsibilities. It provides the operating foundation between **organizational intent** and **reliable execution**.

## What OrgOS provides

| Layer | Responsibility | Current status |
|---|---|---|
| Organization model | Organizations, departments, roles, agent registry | Implemented |
| Goal & work model | Goals, tasks, ownership, dependencies, lifecycle, audit | Implemented |
| Planning & dispatch | Work planning, approval, agent assignment, dispatch | Implemented |
| Agent Runtime | Durable runs, provider adapters, workers, events, approvals, deliverables | Implemented |
| Tool Runtime | Tool registry, agent grants, schema validation, provider tool-calling loop, dedicated workers | Implemented |
| Runtime governance | Organization pause, run limits, execution budgets, approvals, operator controls | Implemented |
| Recovery | Unknown-outcome handling, evidence, operator decisions, replay safeguards | Implemented; downstream guarantees are adapter-specific |
| API identity & tenant scope | Signed bearer-token authentication and organization/route authorization | Enforced at HTTP boundary; resource-level coverage remains partial |
| Worker identity | Signed run-scoped delegation and per-run revocation checks | Enforced for current Agent/Tool execution and recovery replay paths |
| Python sandbox | Constrained container execution with network isolation and resource limits | Experimental; disabled by default |

OrgOS is being built with an explicit distinction between **implemented**, **enforced**, **partial**, and **experimental** capabilities. A feature appearing in the architecture does not automatically mean its security or production guarantees are complete.

## How OrgOS works

OrgOS turns a high-level goal into work that can be assigned, executed, inspected, and recovered.

```text
                    ORGANIZATIONAL INTENT
                             |
                            Goal
                             |
               Organization / Department / Role
                             |
                    Agent capabilities
                             |
                  Planning & task graph
                             |
                       Dispatch
                             |
                    Agent execution
                             |
                Governed Tool Runtime
                  /        |        \\
             Tool grant  Approval  Policy
                  \\        |        /
                     Tool execution
                             |
              Deliverable / Event / Audit
                             |
                  Evaluation & Review
                             |
                Recovery when required
```

1. **Model the organization.** Define organizations, departments, roles, and registered agents.
2. **Describe the work.** Express goals as owned tasks with dependencies and explicit lifecycle states.
3. **Plan and dispatch.** Prepare work, route it to eligible agents, and coordinate execution.
4. **Execute through governed capabilities.** Agents discover and call only tools that are enabled and granted to them. Tool calls pass through validation, policy, approval, and worker execution.
5. **Observe and intervene.** Inspect runs, events, approvals, tool calls, and deliverables from the operator console.
6. **Recover with evidence.** Preserve execution identity and idempotency context; treat ambiguous external outcomes as unknown until they can be resolved safely.

> **Visual guide:** See the [OrgOS System Architecture & Execution Lifecycle](docs/architecture/orgos-visual-architecture.md) for detailed Mermaid diagrams of the runtime components, trust boundaries, goal-to-deliverable flow, and current capability maturity.

## Core design principles

### 1. Organization is a runtime concept

Departments, roles, agents, goals, tasks, and responsibilities are represented as domain objects, not just labels in a prompt. This gives work explicit ownership and a structure that can be inspected and governed.

### 2. Agents execute within boundaries

An agent is not given unrestricted infrastructure access. Tool availability is mediated by registration, grants, schema validation, risk policy, approvals, and server-side execution.

### 3. Governance belongs in the execution path

Approval, budget limits, organization pause, identity checks, and audit records are runtime controls. They are not merely dashboard features added after an agent has acted.

### 4. Failure is a first-class state

A worker crash or timeout does not prove that an external action failed. OrgOS preserves ambiguous outcomes, execution identity, and idempotency context so operators can investigate before deciding whether recovery or replay is safe.

### 5. Security claims require evidence

OrgOS documents the difference between implemented behavior and enforced guarantees. Tests provide evidence for the paths they exercise; they do not imply that every boundary is complete.

## Architecture at a glance

| Component | Technology / responsibility |
|---|---|
| API | FastAPI business API and authorization boundary |
| Operator Console | Next.js workspace for organization, planning, execution, tools, and recovery |
| Persistence | PostgreSQL for business state, execution state, audit history, and migrations |
| Workers | Separate Agent and Tool workers with durable leases and execution ownership checks |
| Model providers | OpenAI-compatible provider integration; deterministic local mock provider for tests |
| Sandbox | Optional Python execution service behind Tool Runtime, private Unix socket, and explicit feature gates |
| Local infrastructure | Docker Compose, PostgreSQL, Redis, and MinIO |

PostgreSQL remains authoritative for business and execution state. Agent and Tool execution are mediated by server-side runtime services; agents and model providers do not receive direct database access or unrestricted infrastructure credentials.

## Quick Start

### Requirements

- Docker Compose
- Python 3.12
- Node.js 20 (for local web console development)

### Start the local services

```bash
cp .env.example .env
docker compose up -d --build
```

Local endpoints:

- API: http://localhost:8000
- OpenAPI: http://localhost:8000/docs
- Web console: http://localhost:3000 (served by Docker Compose; for hot-reload development run the dev server from `apps/web` with `npm install && npm run dev`)

### Authentication

All business API requests under `/api/v1` require a valid signed bearer token. Configure `API_ACCESS_TOKEN_SECRET` in `.env` and use a short-lived token issued by a trusted identity service. OrgOS validates access tokens; it does not act as the identity provider or mint user access tokens.

The web console accepts the token through its shared API identity control.

> **Local development only:** the current deployment guard remains in place. Do not expose OrgOS or its sandbox to untrusted users or networks. Review [Current System Status](docs/engineering/current-system-status.md) and [Security Boundaries](#security-and-deployment-boundaries) before running it.

## Security and deployment boundaries

Security is part of the product architecture, and its current limitations are intentionally visible.

- Business API routes under `/api/v1` require signed bearer-token authentication. Organization scope and route permissions are checked centrally.
- Resource-level authorization coverage is not yet complete across every nested resource and action.
- Agent and Tool workers use signed, run-scoped identity delegation. Per-run revocation is enforced across the current execution and recovery replay paths.
- High-risk operations use explicit approval and audit records.
- Ambiguous non-idempotent outcomes are not automatically replayed.
- Exactly-once external side effects are **not** claimed unless a specific downstream adapter forwards the original idempotency identity and the downstream guarantee has been verified.
- The Python sandbox is experimental, disabled by default, and is **not** a hardened boundary for hostile code or production multi-tenant isolation. Do not run untrusted code in it or mount secrets into it.

**Deployment status:** run OrgOS only in a trusted local development/test environment until the remaining identity, resource-authorization, recovery, and sandbox boundaries are closed and independently verified.

See:
- [Current System Status](docs/engineering/current-system-status.md)
- [Engineering Standards v1](docs/engineering/engineering-standards-v1.md)
- [API Authentication and Tenant Authorization](docs/security/api-authentication-phase-a.md)
- [Worker Identity Delegation](docs/security/worker-identity-delegation.md)

## Project Status

### Current mainline

The current `main` branch includes the organization core, planning and dispatch workflows, Agent Runtime, Tool Runtime with provider tool calling, execution governance, operator recovery, HTTP API authentication/tenant authorization, and run-scoped worker identity delegation.

The latest mainline verification recorded in this repository is CI run **#494** for PR #21: Ruff, Alembic upgrade/check, 132 Python tests passed (2 skipped), Web production build, and Compose Smoke. See [Current System Status](docs/engineering/current-system-status.md) for the verified baseline and known limitations.

### In progress: Phase A.3 security closure

[Draft PR #23](https://github.com/ZXQ1227/orgos/pull/23) advances global identity revocation, sandbox invocation identity isolation, recovery authorization, cross-tenant tests, and worker-crash recovery. Its latest reported CI run **#622** passed (154 tests passed, 2 skipped, including signed Sandbox and worker-crash E2E coverage).

**This work is not merged into `main`.** Remaining acceptance work includes additional API-authenticated cross-tenant coverage, deterministic revocation races at real execution boundaries, downstream side-effect evidence tests, and independent security review. Do not interpret the PR or its CI result as a production-readiness claim.

### Long-term vision: a self-evolving AI organization

The current product is an **Autonomous Organization Runtime**.

The long-term direction is a **Self-Evolving AI Organization**: an organization that learns from evaluated execution, identifies reusable capabilities, proposes improvements to skills and operating procedures, and evolves agent and team configurations through governed review and release.

The intended user-facing form is an **AI Company OS**: a workspace where people can create, operate, supervise, and continuously improve AI teams around real goals.

This is a product direction, not a claim that autonomous self-modification is currently delivered.

## Development

Run the core checks locally:

```bash
pip install -e '.[dev]'
ruff check .
alembic upgrade head
alembic check
pytest
```

The GitHub Actions CI pipeline also builds the web console and runs a Docker Compose smoke test. See [CI workflow](.github/workflows/ci.yml).

Contributions should follow the repository's [Engineering Standards](docs/engineering/engineering-standards-v1.md) and [Design System & Workbench UX Standards](docs/design/README.md). In particular, changes to execution, authorization, recovery, and sandbox boundaries should include negative tests and explicit evidence for the guarantees they claim.

## Documentation

- [End-to-end two-Agent product launch demo](docs/demo/two-agent-product-launch.md)
- [OrgOS console showcase preview](docs/assets/orgos-console-preview.svg)
- [Visual system architecture & execution lifecycle](docs/architecture/orgos-visual-architecture.md)
- [Current system status and security boundaries](docs/engineering/current-system-status.md)
- [Engineering Standards v1](docs/engineering/engineering-standards-v1.md)
- [Design System & Workbench UX Standards](docs/design/README.md)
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

<div align="center">

**Infrastructure makes agents executable. Runtime makes organizations operational. Intelligence makes organizations better.**

</div>
