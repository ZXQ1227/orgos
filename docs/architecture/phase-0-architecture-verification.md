# Phase 0.1 Architecture Verification

## Verified by automated CI

1. Domain state transitions reject illegal moves.
2. High/critical-risk decisions require a scoped approval grant bound to an exact action hash and expiry.
3. Domain code has no imports from web, persistence or orchestration frameworks.
4. API liveness responds independently from dependency readiness.
5. API readiness performs a real PostgreSQL `SELECT 1` check and returns HTTP 503 when the database is absent or unavailable.
6. Python lint, formatting and PostgreSQL-backed tests run in CI.
7. The Next.js console production build runs in CI.
8. Docker Compose builds the API image and starts the local stack for a readiness smoke test.

## Explicitly not proven

- Alembic migrations and transactional domain repositories
- Redis and MinIO application-level integration
- LangGraph persistence/recovery
- OpenHands sandbox security
- Multi-agent coordination and delegation
- Model quality, evaluation quality and cost controls
- Production secrets management, tenant isolation and threat resistance

## Local checks

~~~bash
pytest
ruff check .
ruff format --check .
cd apps/web && npm install && npm run build
cd ../..
docker compose config --quiet
docker compose up -d --build
curl --fail http://localhost:8000/health/ready
~~~

## Acceptance gates before Phase 1

- Python, web and Compose CI jobs are green.
- API readiness is backed by PostgreSQL, not a placeholder response.
- High-risk approvals cannot be represented by an unscoped boolean.
- Threat model covers prompt injection, tool abuse, secret access, data exfiltration, runaway spend and tenant isolation.
- ADRs are reviewed against executable proof-of-concepts before selecting orchestration and execution engines.
