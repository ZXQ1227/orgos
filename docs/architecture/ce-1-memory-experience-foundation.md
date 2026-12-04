# CE-1: Memory & Experience Foundation

## Status

- Status: CE-1 foundation, occurrence-aware v2 canonicalization, and CE-1.2.3 immutable deterministic assessment are implemented on PR #30. CI #1081 passed on head `d382d579318cdf89575a7d116a9ace56f78fd6df`, including PostgreSQL concurrency/integrity tests, migration downgrade/re-upgrade, full pytest, Compose Smoke, Web, and Desktop Package. CE-1.2.3.6 adds explicit assessment route permission mapping at `c709ba1`; CI #1084 is pending. Skill Candidate and Skill promotion are not implemented.
- Scope: first-party, human-owned experiences extracted from completed Agent Runs.
- Owner model: `owner_issuer + owner_subject_id + source_agent_id`.
- Evidence policy: reference-only. Store source identifiers and hashes, never copied source payloads.
- Migration: `0023_experience_foundation`, following `0022_sandbox_output_contract`.

## Why this phase exists

OrgOS already persists Agent Runs, Run Events, Deliverables, Tool Calls, signed worker delegation, identity revocation, and Audit Events. The existing `AgentCapability` table is a capability label/proficiency record, not a memory store, experience model, or versioned Skill package.

CE-1 introduces the smallest durable layer that can turn an execution into a reviewable learning artifact without changing runtime behavior or granting new permissions.

## Data model

### ExperienceExtractionJob

A durable asynchronous request to extract experience from one Run. The organization-scoped idempotency key and unique (organization, source run, extractor version) constraint prevent duplicate extraction. Worker lease owner, expiry, and monotonically increasing lease generation are reserved for fencing stale workers.

### Experience

A structured learning artifact. The owner is derived from the signed Run delegation, never accepted from the request body. The delegation records the original source issuer separately from the worker delegation issuer, so personal ownership is keyed by the original issuer and subject rather than the worker's internal signing identity. CE-1 accepts only human-originated delegations. Service-originated work is excluded from personal memory until an organization-level ownership and consent model is designed.

Experience statuses are review states, not execution permissions:

- `pending_review`
- `accepted`
- `rejected`
- `archived`

Accepting an Experience does not create, install, publish, or enable a Skill.

### ExperienceEvidenceRef

Evidence is reference-only. Each row stores source type, source ID, optional event type, and SHA-256 source hash. The polymorphic source ID is intentionally not a foreign key to several unrelated tables; the service must resolve the source by type and verify organization/run scope before returning evidence.

## Security and privacy invariants

1. Organization ID is the tenant boundary; there is no separate Tenant table in the current schema.
2. There is no User table. Human ownership uses the verified delegation issuer and subject.
3. The request actor must be authenticated, active, in scope, and match the original Run subject. The Run delegation must be cryptographically verified and not revoked.
4. Historical provenance verification must validate signature and Run/Organization/Agent binding without requiring the delegation's original expiry to remain in the future. This must be implemented as a distinct verifier, not by weakening the active execution verifier.
5. Organization administration does not grant access to a user's private Experience.
6. Cross-organization object lookups should return 404 to avoid confirming resource existence.
7. No raw prompt, provider message, tool input/output, or deliverable body is copied into an Experience. Evidence references and hashes are sufficient for this phase.
8. The extractor consumes a strict allowlist of structured event metadata. Provider message events are excluded.

## Transaction and event behavior

The job state transition, Experience rows, evidence references, Run Event, and Audit Event must commit in one database transaction. CE-1 reuses the current Run Event and Audit Event stores; it does not add a generic event bus or claim that Run Events have the Recovery hash-chain guarantees.

Proposed event types:

- `experience.extraction_requested`
- `experience.extraction_started`
- `experience.record_created`
- `experience.extraction_completed`
- `experience.extraction_failed`
- `experience.extraction_cancelled`

Proposed audit actions:

- `experience.extraction.requested`
- `experience.extraction.cancelled`
- `experience.accepted`
- `experience.rejected`
- `experience.archived`
- `experience.extraction.failed` (including retry exhaustion)

## Worker implementation

The branch includes a dedicated `experience-worker` Compose service. It claims queued or expired jobs with PostgreSQL `FOR UPDATE SKIP LOCKED`, increments a lease generation, and checks the owner/generation/expiry before processing. Identity revocation and invalid historical provenance are terminal failures; transient extraction failures use bounded exponential backoff. The worker does not use Tool Recovery.

## API implementation

The branch exposes the extraction request, owner-scoped job read, owner-scoped Experience list/detail, owner-only accept/reject decisions, and an audited archive transition. Archiving is allowed only after review (accepted or rejected), requires a non-empty reason and expected version, increments the version, and preserves the Experience and evidence rows. The API uses the existing organization permission model, then applies the stricter human owner and Agent-scope checks in the service layer. These endpoints do not publish or install Skills.

Before returning an Experience, the API resolves each evidence reference inside the owning organization and source Run, recomputes the source hash, and fails closed if a source is missing, out of scope, unsupported, or changed. Evidence references are not treated as verified merely because a reference row exists.

## Event and privacy implementation

The extractor reads only existing `run.*` lifecycle events and `tool.call_*` events from the allowlist. It does not read `provider.message`, `provider.turn`, or `provider.tool_result` as extraction inputs. Event evidence hashes the original source payload without persisting it in the Experience; extracted details contain only allowlisted scalar metadata. Deliverables are referenced by ID and existing content hash, never copied into the Experience.

## Worker design (implementation notes)

Use a separate `experience-worker` process so low-priority extraction cannot starve Agent and Tool execution. Claim jobs with PostgreSQL `FOR UPDATE SKIP LOCKED`. Every claim increments `lease_generation`; completion must compare the exact lease owner, generation, and live lease using PostgreSQL `clock_timestamp()`. Expired leases may be reclaimed. Retries are bounded by `max_attempts` and use `next_attempt_at`.

The processing phase must not hold the Job row lock, Run row lock, or identity-subject revocation lock while deterministic extraction is running. This keeps lease takeover and revocation responsive if extraction is delayed. At the persistence boundary, the worker reacquires the source Run lock, rechecks Run revocation and terminal status, acquires the active identity's shared revocation lock, rechecks the live Job lease, then conditionally finalizes the Job with the lease fencing predicate. Experience, evidence, Run Event, and Job transition commit in one transaction. If the lease was reclaimed or either identity/Run was revoked during extraction, the staged result is rolled back.

Lock order at the commit boundary is: source Run row → identity subject lock → fenced Job update. Claiming a Job is a separate short transaction and must commit before processing begins. Avoid introducing a path that holds the Job row lock while waiting for the Run row lock.

These read-only extraction jobs do not use Tool Recovery. Tool Recovery remains reserved for side-effecting tool execution and its existing evidence/replay protocol.

## API contract reference

- `POST /api/v1/organizations/{organization_id}/tasks/{task_id}/execution-runs/{run_id}/experience-extractions`
- `GET /api/v1/organizations/{organization_id}/experience-extractions/{job_id}`
- `GET /api/v1/organizations/{organization_id}/experiences`
- `GET /api/v1/organizations/{organization_id}/experiences/{experience_id}`
- `POST /api/v1/organizations/{organization_id}/experiences/{experience_id}/decision`
- `POST /api/v1/organizations/{organization_id}/experiences/{experience_id}/archive`

The extraction request accepts an idempotency key only. Owner identity is always derived server-side. The decision and archive endpoints are owner-only, human-only, and use optimistic version checking. Archive is restricted to reviewed records and requires a reason. Evidence is re-resolved and hash-verified on reads.



### CE-1.2.1 implementation checkpoint

Migrations `0024_experience_occurrences` and `0025_evidence_occurrence` establish Run-scoped observations and move Evidence ownership to a non-null `occurrence_id`. Historical Experiences and Evidence are backfilled; the database enforces a composite organization/Experience/Occurrence ownership reference. The extraction worker now writes Experience, Occurrence, and Evidence in one transaction. Evidence reads resolve the owning Occurrence, validate its Run and Agent, and re-check the source hash. Cross-Run canonical deduplication remains disabled. CI run #974 passed on commit `1b925e4` across Python, Web, Compose Smoke, and Desktop. The CI workflow now additionally tests downgrade through `0023_experience_foundation` and re-upgrade to head; that new round-trip check is pending.

## Next phase

CE-1.2's occurrence-aware exact deduplication, evidence lineage, deterministic quality assessment, and Skill Candidate gate are specified in [CE-1.2 Experience Deduplication & Quality Governance](ce-1.2-experience-dedup-quality-design.md). This is a proposed design, not an implementation claim. The occurrence model is required before cross-Run deduplication because current evidence references are bound to a single source Run.

## Explicit non-goals

- LLM-based extraction from raw prompts or provider transcripts.
- Vector database or semantic retrieval.
- Team/organization shared memory.
- Skill generation, evaluation, publication, installation, or automatic capability grants.
- Automatic changes to Agent configuration.
- Historical Run backfill.
- Generic event bus / outbox.

## Acceptance criteria before CE-1 is complete

- Alembic upgrade and downgrade work on PostgreSQL 16; `alembic check` reports no model/migration drift.
- Provenance verification validates signed historical delegation without accepting revoked or mismatched Runs.
- Only the active original human subject can request or view personal Experience.
- Cross-organization and cross-user access is denied without existence leakage.
- Extractor allowlist excludes provider messages, tool payloads, and deliverable bodies.
- Job claiming is safe under concurrent PostgreSQL workers; expired leases and fencing tokens prevent stale completion.
- Experience, evidence, Run Event, and Audit Event writes are atomic.
- Owner decisions enforce optimistic concurrency and do not grant runtime capabilities.
