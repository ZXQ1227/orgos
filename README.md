# OrgOS

OrgOS is an autonomous AI company runtime. It turns goals into an accountable organization, coordinates role-based agents, delivers work, governs risk and budget, and improves capabilities from evaluated experience.

> Phase 0.1 foundation. Technology choices remain provisional until their proof-of-concept gates pass.

## Phase 0.1 scope

- FastAPI API with real PostgreSQL readiness checks
- Framework-independent domain core for task lifecycle and scoped approval decisions
- Next.js console placeholder with a production build check
- PostgreSQL/pgvector, Redis and MinIO local infrastructure
- Containerized API and Docker Compose smoke test
- Python lint, unit and PostgreSQL integration checks
- Frontend build in GitHub Actions

Agent orchestration, LLM providers, OpenHands execution and autonomous external actions are intentionally **not** implemented yet.

## Prerequisites

- Python 3.12+
- Node.js 20+
- Docker + Docker Compose plugin

## Quick start

~~~bash
cp .env.example .env
docker compose up -d --build
~~~

API: http://localhost:8000  
API docs: http://localhost:8000/docs  
Web console: run `cd apps/web && npm install && npm run dev`

To run the API outside Docker:

~~~bash
python -m venv .venv
source .venv/bin/activate
pip install -e '.[dev]'
uvicorn orgos_api.main:app --reload --app-dir services/api/src
~~~

## Verification

~~~bash
pytest
ruff check .
cd apps/web && npm install && npm run build
cd ../..
docker compose config --quiet
docker compose up -d --build
curl --fail http://localhost:8000/health/ready
~~~

The PostgreSQL integration test runs when `DATABASE_URL` is set. Without it, readiness correctly returns HTTP 503 rather than claiming that an unavailable database is ready.

## Architecture rules

- Domain code must not import FastAPI, SQLAlchemy, LangGraph, OpenHands or UI modules.
- PostgreSQL is the source of business truth; orchestration checkpoints are execution state only.
- Approval evidence is bound to an exact action hash, scope and expiry. A boolean supplied by an agent is not approval.
- Agent tool access must pass through a server-side policy boundary.
- Skills are immutable after release and require evaluation before promotion.

See [AGENTS.md](AGENTS.md) and [docs/](docs/) before making architectural changes. Never commit `.env` or real credentials.
