# Phase 0 Architecture Verification

## What Phase 0 proves
1. Domain state transitions reject illegal moves.
2. High/critical-risk actions require human approval by default.
3. Domain code has no imports from web, persistence or orchestration frameworks.
4. API liveness/readiness endpoints respond.
5. CI runs tests and lint on pushes and pull requests.

## What it does not prove
Database migrations, transaction behavior, live dependency health, LangGraph persistence/recovery, OpenHands sandbox security, multi-agent coordination, model quality/cost control or production security.

## Local checks
~~~bash
pytest
ruff check .
docker compose config
~~~

## Acceptance gates before Phase 1
- CI green on GitHub.
- Local Docker services start and pass health checks.
- TypeScript console installs and builds.
- Architecture ADRs reviewed against executable proof-of-concepts.
- Threat model covers prompt injection, tool abuse, secret access, data exfiltration, runaway spend and tenant isolation.
