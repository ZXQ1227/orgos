# OrgOS

OrgOS is an autonomous AI company runtime. It turns goals into an accountable organization, coordinates role-based agents, delivers work, governs risk and budget, and improves capabilities from evaluated experience.

> Phase 0 foundation. Technology choices remain provisional until their proof-of-concept gates pass.

## Phase 0 scope

- FastAPI service with liveness/readiness probes
- Framework-independent domain core for task lifecycle and risk policy
- Next.js console placeholder
- PostgreSQL, Redis and MinIO local infrastructure
- Architecture boundary and domain invariant tests
- GitHub Actions CI

Agent orchestration, LLM providers, OpenHands execution and autonomous external actions are intentionally **not** implemented in Phase 0.

## Prerequisites

- Python 3.12+
- Node.js 20+
- Docker + Docker Compose plugin

## Quick start

```bash
cp .env.example .env
docker compose up -d postgres redis minio
python -m venv .venv
source .venv/bin/activate
pip install -e '.[dev]'
uvicorn orgos_api.main:app --reload --app-dir services/api/src
```

Run the web console in another terminal:

```bash
cd apps/web
npm install
npm run dev
```

## Verification

```bash
pytest
ruff check .
```

The default test suite does not require Docker or external model credentials. Readiness can be verified against a running PostgreSQL instance by setting `DATABASE_URL`.

## Architecture rules

- Domain code must not import FastAPI, SQLAlchemy, LangGraph, OpenHands or UI modules.
- Domain records are the source of business truth; orchestration checkpoints are execution state only.
- Agent tool access must pass through a server-side policy boundary.
- High-risk actions are deny-by-default.
- Skills are immutable after release and require evaluation before promotion.

See [AGENTS.md](AGENTS.md) and [docs/](docs/) before making architectural changes. Never commit `.env` or real credentials.