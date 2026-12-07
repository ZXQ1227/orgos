# System Architecture & ADR

## Target shape
Modular monorepo: web console, API/control plane, domain core, orchestration adapter, execution workers, persistence adapters and observability. Domain policy remains authoritative; orchestration/execution engines are replaceable adapters.

## Initial technology decisions

| Concern | Initial choice | Validation gate |
|---|---|---|
| Web | Next.js + TypeScript | Console usability/build |
| API | FastAPI + Pydantic | Typed API contracts and real readiness |
| Domain | Pure Python package | Framework-independent invariants |
| Orchestration | LangGraph candidate | Crash recovery, idempotency, human-in-loop |
| Software execution | OpenHands SDK candidate | Workspace isolation, resource limits, cancellation |
| Database | PostgreSQL + pgvector | Transactional state and retrieval |
| Cache/queue | Redis | Ephemeral coordination, never business truth |
| Object storage | S3-compatible / MinIO | Immutable artifacts and evaluation data |

## Legacy pre-ADR decisions (ADR-001..004)

These entries predate the formal ADR series below and use the legacy short numbering. They remain valid as Phase 0 initial decisions:

- **ADR-001 (legacy): Domain-first modular monolith** — Accepted. Split services only when scaling, security or ownership requires it.
- **ADR-002 (legacy): Business state vs execution checkpoint** — Accepted. PostgreSQL is the canonical business ledger; orchestrator checkpoints are not.
- **ADR-003 (legacy): Scoped human approval** — Accepted. Approval grants bind to exact action hash, scope and expiry; consumption is atomic or idempotency-protected.
- **ADR-004 (legacy): Governed skills** — **Still Proposed**; not frozen. Requires provenance, automated evaluation and promotion approval before acceptance.

## Formal ADR series (Phase 0) — FROZEN 2026-12-02

Canonical records live in `phase-0/adr/`. All seven are **Accepted** with explicit inter-decision constraints recorded in each file's "Relations and constraints" section.

| ADR | Title | Status | Key constraint carried |
|---|---|---|---|
| 0001 | Organization-Centric Identity and Tenancy | Accepted | Deny-by-default org-scoped authorization for all identity classes |
| 0002 | Runtime Contract and Topology | Accepted | One Org + one Runtime per Execution; explicit many-to-many Runtime Binding |
| 0003 | Managed VM Backend for macOS Local Runtime | Accepted* | *Conditional on Phase 2 prototype gate; no guest Docker socket to host tools |
| 0004 | Desktop and Server Responsibility Boundary | Accepted | Desktop/WebView untrusted; server owns identity authority |
| 0005 | Data Ownership and Runtime Portability | Accepted | No implicit cross-runtime sync; explicit manifests and redaction |
| 0006 | Security and Execution Trust Boundaries | Accepted | Security gates block Team exposure; revocation rechecked at sensitive boundaries |
| 0007 | Independent Versioning and Compatibility | Accepted | Independent component versions; unsupported contract versions fail closed |
| 0008 | Versioned Role Capability Requirements | Proposed | Role expectations are versioned and separate from Agent evidence, Task requirements, and authorization |

Constraint backbone: **0001 (identity/tenancy)** grounds **0002 (topology)** and **0006 (trust boundaries)**; **0006** constrains **0003 (VM backend)**, **0004 (desktop boundary)** and **0005 (data portability)**; **0007 (versioning)** cross-cuts contract, VM image and asset-format evolution.

## Open proof gates
LangGraph crash recovery; OpenHands sandbox security; agent delegation limits; runaway-cost prevention; atomic approval consumption; ADR-0003 Phase 2 VM prototype (boot time, footprint, durability, upgrade, crash recovery); legacy ADR-004 governed-skills acceptance.
