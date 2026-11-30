# OrgOS

OrgOS is an autonomous AI company runtime. It turns goals into an accountable organization, coordinates role-based agents, delivers work, governs risk and budget, and improves capabilities from evaluated experience.

> Phase 1 organization core. Agent execution and external side effects are intentionally not enabled.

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

## Useful API sequence

1. POST /api/v1/organizations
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

The current API has no authentication or tenant authorization. Keep it on localhost and do not expose it to an untrusted network. AgentInstance records are metadata only; no model or tool execution is connected. Read docs/architecture/phase-1-implementation.md and AGENTS.md before extending the system.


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

Tool execution, sandboxing, streaming heartbeats, token/cost accounting, in-flight cancellation, delegation and production auth remain out of scope.
