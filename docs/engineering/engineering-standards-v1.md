# Engineering Standards v1

Status: **Active baseline with explicitly open enforcement work**  
Version: 1.0.0  
Applies to: the entire OrgOS repository

This document defines engineering requirements and the automated evidence required to claim compliance. A written rule without an executable check is not a completed control. A passing test is evidence only for the path it exercises.

## 1. Compliance vocabulary

Every capability and control must use one of these states in documentation:

- **Implemented**: code exists and focused tests verify the intended behavior.
- **Enforced**: a runtime or CI control prevents prohibited behavior; negative tests verify bypass attempts fail.
- **Experimental**: usable under explicit restrictions, not a production security boundary.
- **Partial**: some paths are covered; coverage gaps are named.
- **Planned**: not implemented.
- **Deprecated**: retained for compatibility or history, not recommended for new work.

Do not infer production readiness from a Docker service starting, an endpoint returning 200, or a mocked test passing.

## 2. Security baseline

### 2.1 Test and environment isolation

Requirements:
- Destructive integration tests must use `ORGOS_TEST_DATABASE_URL`, never silently fall back to `DATABASE_URL`.
- Test DB must be PostgreSQL, have an explicit test-only database name (`test_*` or `*_test`), and use a local/test-network host allowlist.
- The application `DATABASE_URL` used by API integration tests must exactly match the validated test URL.
- A missing or invalid test URL must skip only when the suite is intentionally run without integration infrastructure; a configured but unsafe URL must fail immediately.
- No test may run `drop_all`, truncate, reset, or destructive migrations against a shared or production database.

Automated acceptance:
- Unit tests cover missing URL, unsupported scheme, non-allowlisted host, unsafe database name and mismatched application URL.
- CI provisions a dedicated `orgos_test` database and exports both variables to that same database.
- Repository architecture test scans for destructive database operations and requires their fixture to depend on the validated test database fixture.

### 2.2 Identity, authentication and tenant/resource authorization

Requirements:
- Every non-health API route must authenticate a principal. Health/readiness endpoints may be explicitly public and must disclose no tenant data.
- Every organization-scoped operation must authorize organization membership and the specific resource/action. Checking that an organization exists is not authorization.
- Resource lookups and writes must be tenant-scoped in SQL predicates, including nested resources, workers, caches, event streams and recovery operations.
- Client-supplied organization, actor, role, grant, approval or permission claims are untrusted. Resolve identity from a verified credential.
- Authorization is deny-by-default. Missing, malformed, expired, wrong-audience or out-of-scope credentials fail closed.
- Privileged operations use short-lived, signed, scoped credentials; approval remains bound to action hash, organization, resource scope and expiry.
- Do not expose the API to untrusted networks until all route families and background execution paths satisfy this section.

Automated acceptance:
- Route inventory test enumerates FastAPI routes and fails if a non-public route has no declared auth policy.
- Tests cover unauthenticated, expired, malformed, wrong issuer/audience, wrong tenant, wrong resource, insufficient permission and cross-tenant nested-resource access.
- Negative tests verify that guessed UUIDs and organization IDs do not disclose another tenant's resources.
- CI runs authorization tests against every route family, not only Tool Runtime endpoints.

Current status: **Enforced for HTTP entry points; Partial for end-to-end execution identity**. Every `/api/v1` business router inherits centralized bearer authentication, tenant-scope checks and route permission mapping; health probes remain public. The web console forwards a session-scoped token. Background Agent/Tool workers do not yet receive a verified delegated principal or re-check end-user authorization, so keep deployment restricted to trusted local development. See [Phase A API authentication contract](../security/api-authentication-phase-a.md).

### 2.3 Sandbox boundary

Requirements:
- Treat the current Python sandbox as **Experimental** and unsuitable for hostile multi-tenant code.
- Keep it disabled by default. Never mount API credentials, provider keys, database credentials, Docker socket or host paths into the sandbox.
- Preserve network isolation, non-root execution, read-only root filesystem, dropped capabilities, no-new-privileges and CPU/memory/process/time/output limits.
- Validate request and response schemas at the Tool Runtime boundary. Bound input size, output size, wall time and concurrency.
- Sandbox control socket must be private to the required services; callers must not be able to forge worker identity or bypass Tool Runtime policy.
- A production-grade claim requires an explicit threat model, tenant isolation evidence, kernel/container escape assessment, syscall policy, secret isolation, resource exhaustion tests and security review.

Automated acceptance:
- Compose policy test checks `network_mode: none`, read-only root, non-root UID, `cap_drop: ALL`, `no-new-privileges`, pids/memory/CPU limits and absence of published ports/secrets.
- Runtime tests cover timeout, oversized input/output, malformed protocol, concurrent requests, worker crash and socket permission failures.
- Security tests prove disabled-by-default and deny sandbox execution when environment policy forbids it.

## 3. Reliability baseline

### 3.1 Database migrations and compatibility

Requirements:
- Every schema change is a versioned Alembic migration. Never edit an already-released migration; add a forward migration.
- CI must test both empty-database upgrade and upgrade from the previous supported schema with representative persisted data.
- Validate indexes, foreign keys, uniqueness, server defaults and tenant constraints after migration.
- Use Expand-Migrate-Contract for changes that span multiple deploys or versions.
- Downgrade support must be explicit. If downgrade is unsafe, document why and provide a forward recovery procedure.

Automated acceptance:
- Empty DB: `alembic upgrade head` followed by `alembic check`.
- Historical DB: restore a versioned fixture, upgrade to head, and assert data invariants and tenant relationships.
- Migration test validates schema constraints and migration graph continuity.
- No test may rely exclusively on ORM `create_all` as evidence that migrations work.

### 3.2 Worker lifecycle and crash recovery

Requirements:
- Workers expose startup/readiness and graceful shutdown semantics.
- Every claim has a lease, heartbeat and fencing identity; stale workers cannot commit after ownership is lost.
- Retry classification distinguishes safe retry, permanent failure and ambiguous external outcome.
- Unknown external outcomes are not replayed automatically. Preserve the original ToolCall identity and idempotency key.
- Dead-letter, backlog age, lease expiry and repeated failure must be observable and actionable.

Automated acceptance:
- Integration tests inject crashes after claim, after external completion but before DB commit, and after DB commit but before acknowledgement.
- Concurrency tests prove only the current lease/fencing owner can commit.
- Recovery E2E verifies receipt binding, output schema validation, original idempotency-key inheritance, duplicate submission handling and operator intervention.
- Compose smoke test submits a real local deterministic task/tool call, observes worker completion and validates persisted outcome.

### 3.3 Idempotency and external side effects

Requirements:
- Idempotency key scope and retention are explicit per operation.
- Same key + same canonical payload returns the original logical result; same key + different payload returns conflict.
- Persist intent before side effect and outcome after side effect. Handle the crash window as an ambiguous outcome.
- Do not claim exactly-once unless the downstream provider guarantees it for the same key and the guarantee is verified.

Automated acceptance:
- Unit/API tests cover duplicate, payload mismatch, concurrent duplicate and retry after timeout.
- Recovery tests assert that the original call ID and key are reused.
- Provider contract tests distinguish mocked idempotency from verified downstream idempotency.

## 4. Engineering automation baseline

### 4.1 Reproducible builds and dependency governance

Requirements:
- Commit Python and npm lockfiles; CI uses locked installation (`pip --require-hashes` or equivalent lock workflow and `npm ci`).
- Pin container images to explicit versions; production images should use immutable digests.
- Pin GitHub Actions to reviewed commit SHAs.
- Separate runtime and development dependencies; review dependency changes and license/security advisories.

Automated acceptance:
- CI fails when lockfiles are stale or dependency manifests changed without lockfile updates.
- Dependency audit and secret scan run on pull requests.
- Docker build consumes locked dependencies and produces a reproducible dependency set.

### 4.2 CI quality gates

Required pull-request gates:
1. Ruff lint and format check.
2. Python type checking for the declared typed surface.
3. Python unit, API and integration tests.
4. Alembic empty and historical-data migration tests.
5. Frontend lint, typecheck, unit tests and production build.
6. Compose smoke including API, worker, tool-worker and sandbox protocol.
7. Architecture boundary and API auth-coverage tests.
8. Dependency audit, secret scan and static security analysis.
9. Recovery/idempotency fault-injection suite for changes touching execution paths.

A skipped test must be reported as skipped, not passed. Live-provider tests remain a separately labelled optional gate unless a deterministic provider contract environment is available.

### 4.3 Architecture and API contract tests

Requirements:
- Domain packages cannot import API frameworks, persistence, provider SDKs or UI packages.
- Routers handle transport concerns; use cases/services own workflows; repositories own persistence; policy modules own authorization decisions; adapters own external integrations.
- API error shape, pagination, validation, status codes and compatibility rules are consistent and documented.
- Architecture changes update the closest ADR/spec and current system status.
- Web Console (`apps/web/`) and macOS Launcher (`desktop/macos/`) changes follow the canonical [Design System & Workbench UX Standards](../design/README.md), including token usage, accessibility, organization-switch isolation, and governance UX truthfulness.

Automated acceptance:
- Import-boundary tests enforce domain isolation and approved dependency direction.
- Route inventory enforces auth-policy declaration and public-route allowlist.
- OpenAPI snapshot/contract tests detect unintended breaking changes.
- Static checks reject direct provider/network/shell access from domain code.

### 4.4 Documentation state validation

Requirements:
- README and architecture docs must distinguish current behavior from historical phase plans.
- Capability-evolution records must distinguish design-only, schema-persisted, evaluated, human-reviewed, and released states. Persisted assessment data alone does not establish a validated quality evaluator or authorize Skill creation/release.
- Every security/reliability capability states its maturity using the vocabulary in section 1.
- Each major architecture document records last verified commit or verification date.
- Historical plans remain useful but cannot be mistaken for current system truth.

Automated acceptance:
- CI validates internal Markdown links.
- A machine-readable capability status manifest is the source for status tables in current-system-status.
- CI checks that required status labels exist for sandbox, auth, recovery, provider integrations and infrastructure services.

## 5. Observability and operations

Requirements:
- Propagate `request_id`, `trace_id`, `organization_id`, `task_id`, `run_id`, `tool_call_id`, `worker_id` and `recovery_episode_id` where applicable.
- Track API latency/errors, queue depth/age, lease expiry, run outcomes, provider tokens/cost, tool unknown outcomes, sandbox resource use and recovery intervention.
- Redact credentials and sensitive payloads. Define retention and access policy for logs, traces and audit events.
- Document backup/restore and run recovery drills.

Automated acceptance:
- Log schema tests ensure correlation fields and secret redaction.
- Metrics smoke tests assert critical counters/histograms are emitted for success and failure paths.
- Restore drill validates database and object-store recovery from documented backups.

## 6. Pull request completion checklist

A change is complete only when:
- [ ] Implementation and documentation agree; maturity labels are accurate.
- [ ] Positive and negative tests cover changed behavior and trust boundaries.
- [ ] Tenant boundaries, concurrency, retries and ambiguous outcomes were considered.
- [ ] Migrations and compatibility were tested when schema changes.
- [ ] Relevant CI gates ran; skipped checks are listed.
- [ ] No secrets, customer data or generated artifacts were added.
- [ ] Remaining risks and follow-up work are explicit.

## 7. Rollout order

1. Close destructive test DB exposure and proxy auth-header forwarding.
2. Introduce full principal authentication and tenant/resource authorization for every API route and worker path; retain local-only deployment restriction until complete.
3. Formalize sandbox threat model and enforce production disablement until security review.
4. Add historical migration tests and worker/recovery fault-injection E2E.
5. Lock dependencies and images; strengthen CI quality gates.
6. Add architecture/API/documentation state checks and observability gates.

This v1 document establishes requirements and acceptance criteria. Items marked Partial or Experimental are not declared complete by the existence of this document.
