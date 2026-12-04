# Current System Status

Last mainline code verification: PR #21 CI run **494** passed at commit `cfd1fb61f2055d8922e7d5d9d12620f296e786ab`. The corresponding merge commit on `main` is `5621fa840043a6f5b6ee436a9fd339cae9dbd6ef`. CI covered Ruff, Alembic upgrade/check, 132 Python tests (2 skipped), Web production build, and Compose Smoke.  
Status vocabulary: see [Engineering Standards v1](engineering-standards-v1.md).

This document describes the merged `main` baseline. Work on an unmerged branch or Draft PR is not counted as implemented in mainline status.

| Area | Status | Notes |
|---|---|---|
| Organization / Department / Role / Agent registry | Implemented | PostgreSQL-backed API and console |
| Goal / Task / dependency graph | Implemented | Domain state machine, ownership, dependencies, and audit records |
| Planning and dispatch | Implemented | Planning/approval and agent assignment workflows |
| Agent execution runtime | Implemented | Durable runs, provider adapters, worker execution, approvals, events, and deliverables |
| Provider tool calling | Implemented | OpenAI-compatible function-calling loop is routed through the governed Tool Runtime; sequential tool execution and loop limits apply |
| Tool Runtime | Implemented | Registry, Agent grants, schema validation, Tool Calls, approvals, worker leases, audit, and recovery |
| Runtime governance | Implemented | Organization pause, active-run limits, run budgets, approvals, and operator controls |
| General API authentication | Enforced (HTTP) | All `/api/v1` business routes require signed HS256 bearer tokens; health probes remain public. Trusted issuer and key rotation are external responsibilities |
| Tenant authorization | Enforced (HTTP) | Organization path scope and route permissions are checked centrally; organization listing is filtered to token tenant claims |
| Resource authorization | Partial | Nested Agent/run/Tool reads have scoped checks; remaining resource/action policy and cross-tenant negative coverage require expansion |
| Python sandbox | Experimental | Container hardening controls exist; not a hostile-code or production multi-tenant boundary; disabled by default |
| Idempotency and recovery | Implemented | ToolCall idempotency, lease/fencing, evidence-based operator recovery, and replay safeguards; downstream guarantees remain adapter-specific |
| Database migrations | Implemented | Alembic migrations and CI upgrade/check; historical populated-database upgrade coverage remains open |
| Worker identity propagation | Enforced (run-scoped) | Signed, run-bound delegation is verified at Agent/Tool Worker claim and execution; per-run revocation is persisted, audited, and blocks queued execution and current recovery replay. Global identity-provider revocation and Sandbox identity isolation remain open on main |
| Global identity revocation and Sandbox identity boundary | In progress (not merged) | Draft [PR #23](https://github.com/ZXQ1227/orgos/pull/23) reports CI run #622 passed; remaining acceptance criteria are listed in the PR. These changes are not part of main |
| Reproducible builds | Partial | Dependency ranges and floating image/action tags remain |
| CI quality gates | Partial | Ruff, migration checks, pytest, web build, and Compose smoke; type/security/lockfile gates remain |
| Observability / operations | Partial | Health/readiness exists; end-to-end correlation, SLOs, alerting, and restore drills remain |

## Deployment boundary

HTTP API authentication and tenant authorization are enforced. Per-run execution delegation revocation is enforced for Agent and Tool execution and the current recovery replay path. Global identity-provider revocation, complete resource-level authorization coverage, and Sandbox identity isolation remain incomplete on `main`; deploy only in a trusted local development/test environment. Do not expose the API or sandbox to untrusted networks or users.

The Python sandbox is experimental containment, not a hardened hostile-code or production multi-tenant boundary. Exactly-once external side effects are not guaranteed unless a concrete downstream adapter forwards the original idempotency key to a downstream system that enforces it and that behavior has been verified.


## Unmerged Capability Evolution work

PR #30 is a Draft and is not part of the verified mainline baseline. Its current branch includes CE-1.2.2 versioned Experience/Occurrence persistence and the initial CE-1.2.3.1 ExperienceAssessment persistence slice. Migration 0030 adds tenant-bound assessment records, target/policy idempotency, score and integrity constraints, and a database UPDATE guard. The ORM and read schema are present. The assessment evaluator, evidence snapshot loader, write/read API, PostgreSQL migration/immutability tests, and CI verification remain pending. Do not treat this work as production-enforced or merge-ready until all required checks pass on the same PR head.


## CE-1.2.3.2 deterministic assessment engine (unmerged PR #30)

The PR branch now contains a pure deterministic assessment engine and bounded canonical occurrence/evidence snapshot builder. It checks occurrence observation hashes, deduplicates exact snapshot rows, rejects conflicting IDs and duplicate source Run identities, computes five weighted dimensions, and emits contradiction signals. Missing evidence is incomplete; explicit verification mismatch or conflicting hashes for the same source identity is a hard failure that forces score zero.

The engine accepts evidence verification status only as a trusted internal input. The existing Experience read path has a source-reference verifier, but it is not yet reused by an assessment-specific bounded batch loader. No assessment persistence service or HTTP API is wired yet. Unit tests are authored but not executed; no CI result is available for the current PR head.


## CE-1.2.3.3 verified assessment snapshot loader (unmerged PR #30)

Implemented `experience_assessment_snapshot.py` with bounded Experience/organization/Agent-scoped Occurrence and EvidenceRef reads, batched current-source loading, and hash/linkage verification for Run, Run Event, and Deliverable evidence. Unsupported Tool Call evidence is marked mismatch. The existing Experience read route now uses the shared verifier. Limits: 500 occurrences and 2,000 evidence references; legacy observations without a supported hash are rejected.

The loader is not yet wired to scoring or persistence. Tests are authored, not executed; no CI result is available for the latest head.
