# OrgOS

OrgOS is an autonomous AI company runtime. It turns goals into an accountable organization, coordinates role-based agents, delivers work, governs risk and budget, and improves capabilities from evaluated experience.

> Phase 1 organization core. Agent execution and external side effects are intentionally not enabled.

## Engineering baseline

- [Engineering Standards v1](docs/engineering/engineering-standards-v1.md)
- [Current system status and security boundaries](docs/engineering/current-system-status.md)
- [Phase A API authentication and tenant authorization](docs/security/api-authentication-phase-a.md)
- [Phase A.1 worker identity delegation](docs/security/worker-identity-delegation.md)
- [Phase A.2 execution-time authorization and revocation](docs/security/worker-identity-delegation.md#phase-a2-boundary)

## What exists

- FastAPI API and Next.js console scaffold
- PostgreSQL business schema with Alembic migrations
- Organization, Department, Role and AgentInstance registry
- Goal, Task and TaskDependency work graph
- Domain task state machine
- Audit event records for mutations
- PostgreSQL, Redis and MinIO local infrastructure
- CI for lint, migrations, API integration tests, web build and Compose smoke test

## Quick start

    cp .env.example .env
    docker compose up -d --build

API: http://localhost:8000  
OpenAPI: http://localhost:8000/docs  
Web console: cd apps/web && npm install && npm run dev

## API authentication

All business API requests under `/api/v1` require a signed Bearer token from a trusted identity issuer. Configure `API_ACCESS_TOKEN_SECRET` in `.env`, then paste the short-lived token into the shared API identity control at the top of the web console. The identity service must issue `org_ids` and route permissions; OrgOS does not mint access tokens. See [the Phase A token contract](docs/security/api-authentication-phase-a.md).

## Useful API sequence

1. POST /api/v1/organizations (requires `org.create`)
2. POST /api/v1/organizations/{id}/departments
3. POST /api/v1/organizations/{id}/roles
4. POST /api/v1/organizations/{id}/agents
5. POST /api/v1/organizations/{id}/goals
6. POST /api/v1/organizations/{id}/tasks
7. Add task dependencies and transition tasks through the domain lifecycle.

## Development checks

    pip install -e '.[dev]'
    ruff check .
    alembic upgrade head
    alembic check
    pytest

## Security boundary

All business HTTP routes under `/api/v1` now enforce signed-token authentication, organization scope and route-level permissions. Agent and Tool workers now receive a signed, run-scoped delegation and verify it before claim and execution. This is not yet live identity-provider revocation or complete authorization for every recovery/sandbox path, so the API startup guard still permits only `APP_ENV=local` or `test`. Keep the service on a trusted local network and do not expose it to untrusted users. The Python sandbox remains experimental. See [Current system status](docs/engineering/current-system-status.md) and [Phase A security contract](docs/security/api-authentication-phase-a.md).


## Phase 2.3: Agent Execution Runtime

The execution vertical slice adds durable PostgreSQL runs, risk-bound approval, a worker, OpenAI-compatible text provider, deterministic local mock provider, retry leases, event history and Markdown deliverables.

Set `AGENT_RUNTIME_API_KEY`, then configure an Agent with provider `openai-compatible` and a model ID. For local deterministic tests, use provider `mock` (disabled in production).

```bash
docker compose up -d --build
```

API endpoints:
- POST/GET `/api/v1/organizations/{org}/tasks/{task}/execution-runs`
- POST `/api/v1/organizations/{org}/tasks/{task}/execution-runs/{run}/approval`
- GET `/api/v1/organizations/{org}/tasks/{task}/execution-runs/{run}/events`
- GET `/api/v1/organizations/{org}/tasks/{task}/execution-runs/{run}/deliverables`

Tool execution, sandboxing, streaming heartbeats and token/cost accounting are covered by later runtime phases. Run-scoped worker identity delegation is documented in [Phase A.1](docs/security/worker-identity-delegation.md); production authorization remains blocked pending Phase A.2.


## Phase 2.3.1: Execution Console and Runtime Governance

Open the operator console at `/execution`. It provides run inspection, event timelines, deliverables, high-risk approvals, cancellation requests, manual retries, organization pause, active-run limits and budget policy.

For monetary budgets, configure provider token rates in `.env` (micro-USD per one million tokens):

```dotenv
AGENT_RUNTIME_INPUT_PRICE_PER_1M_MICROS=
AGENT_RUNTIME_OUTPUT_PRICE_PER_1M_MICROS=
```

Set the organization monthly budget and per-run maximum in the console. Both rates and a per-run maximum are required before monetary budgets can be enabled. Check the provider's current pricing before configuring these values.

See [Phase 2.3.1 architecture and limits](docs/architecture/phase-2-3-1-execution-control-plane.md).


## Phase 2.4: Agent Tool Runtime + Sandbox

The Tool Console is available at `/tools`. Register tools, grant them explicitly to Agents, inspect calls and approve high-risk invocations. The calculator is enabled by default. Python sandbox execution is experimental and disabled by default.

To unlock the experimental Python tool locally, set `SANDBOX_PYTHON_ENABLED=true` in `.env`, restart the API and tool-worker, then enable `python_sandbox` in the Tool Console and grant it to an Agent. Every invocation requires human approval.

The sandbox has no network namespace, no published port, a private Unix socket, non-root execution, a read-only root filesystem, dropped Linux capabilities and resource limits. It is **not** a hardened boundary for hostile code; do not expose it to untrusted users or mount secrets into it.

See [Phase 2.4 architecture and threat model](docs/architecture/phase-2-4-agent-tool-runtime-sandbox.md).
