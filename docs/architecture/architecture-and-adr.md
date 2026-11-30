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

## ADR-001: Domain-first modular monolith
Accepted for Phase 0. Keep business entities and invariants independent from infrastructure. Split services only when scaling, security or ownership requires it.

## ADR-002: Business state vs execution checkpoint
Accepted. PostgreSQL owns tasks, approvals, assignments, budgets and audit records. Orchestrator checkpoints store resumable graph execution state and are not the canonical business ledger.

## ADR-003: Scoped human approval
Accepted for the domain policy contract. High/critical-risk actions require an approval grant bound to the exact action hash, scope and expiry. Revoked, consumed, expired or mismatched grants are denied. The application layer must load approval evidence from trusted persistence; an agent-provided boolean is never evidence. Consumption must be atomic with execution or protected by an idempotency record.

## ADR-004: Governed skills
Proposed. Skill versions are immutable after release. Candidate changes require provenance, automated evaluation and promotion approval.

## Open proof gates
LangGraph crash recovery; OpenHands sandbox security; tenant boundary strategy; agent delegation limits; runaway-cost prevention; atomic approval consumption.
