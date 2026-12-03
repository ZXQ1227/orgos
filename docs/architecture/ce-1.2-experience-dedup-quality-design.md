# CE-1.2 Experience Deduplication & Quality Governance

Status: proposed design, not implemented
Parent: CE-1 Capability Evolution Engine
Scope: exact deduplication, provenance-preserving observations, deterministic quality assessment

## 1. Problem statement

CE-1 currently computes a deterministic fingerprint from organization, owner, Agent, experience type, and normalized details. The database uniqueness constraint is scoped to `(extraction_job_id, fingerprint)`. Because one extraction job belongs to one Run, the same fingerprint can still be inserted by a later Run.

A global unique constraint on Experience alone would be unsafe: the current evidence verifier binds every evidence reference to the single `Experience.source_run_id`. Reusing an Experience across Runs without changing that model would either discard provenance or incorrectly validate evidence against the wrong Run.

CE-1.2 must therefore deduplicate the knowledge record while preserving every independent observation and its evidence lineage.

## 2. Normative decisions

1. **No destructive deduplication.** Never delete a duplicate observation merely because its content fingerprint matches.
2. **Experience is the canonical pattern.** An Experience represents a reusable, owner-scoped pattern and retains its review lifecycle.
3. **Occurrence is the provenance unit.** Each source Run that independently exhibits the pattern creates an immutable ExperienceOccurrence.
4. **Evidence belongs to an occurrence.** Evidence from Run B must never be verified using Run A's identity, scope, or source metadata.
5. **Exact dedup first.** CE-1.2 uses deterministic canonicalization and exact hashes only. Semantic similarity and LLM clustering are explicitly deferred.
6. **No automatic approval.** New occurrences never change rejected/archived records back to pending or accepted. They also never grant runtime capabilities.
7. **Confidence is not quality.** The extractor's confidence field is not a calibrated quality score. Keep extraction confidence and quality assessment separate.

## 3. Data model evolution

### Experience

Retain the existing owner, Agent, type, content, status, version, and review fields. Add a fingerprint algorithm/version marker so future canonicalization changes do not silently collide with old hashes.

The current `source_run_id` and `extraction_job_id` remain as origin pointers for backward compatibility during migration. They are not sufficient to represent all provenance after deduplication and must no longer be used to validate every evidence reference.

### ExperienceOccurrence

Add an append-only table with:

- `id`
- `organization_id`
- `experience_id`
- `extraction_job_id`
- `source_run_id`
- `source_agent_id`
- `fingerprint`
- `observed_at`
- `created_at`

Constraints:

- Unique `(experience_id, source_run_id)` for one canonical pattern per Run.
- Unique `(extraction_job_id, fingerprint)` to make job replay idempotent.
- Foreign keys and organization-scoped consistency checks must prevent cross-organization links.
- The owner and Agent scope must match the canonical Experience; enforce in the service and, where practical, with composite constraints.

### ExperienceEvidenceRef

Add a non-null `occurrence_id` foreign key after a migration that backfills one occurrence for every existing Experience from its current source Run and extraction job.

Change evidence uniqueness from `(experience_id, source_type, source_id)` to occurrence scope, such as `(occurrence_id, source_type, source_id)`.

Evidence verification must resolve the occurrence first, then verify the source against that occurrence's organization, Run, and Agent. The API may present evidence grouped by occurrence or flattened with explicit occurrence metadata, but must never hide which Run supplied it.

### ExperienceAssessment

Add an append-only assessment table:

- `id`, `organization_id`, `experience_id`
- `experience_version`, `content_hash`, `policy_version`
- `assessment_type` (initially deterministic)
- `score`, `decision`
- `signals_json` containing explainable, non-sensitive signal values
- `created_at`

An assessment is valid only for the exact Experience version and content hash it evaluated. Any content-changing revision requires a new assessment. Review decisions remain human-owned and separately audited.

## 4. Fingerprint and concurrency

Fingerprint v2 is computed from a canonical, normalized payload:

- organization ID
- owner issuer and subject
- source Agent ID
- experience type
- normalized allowlisted details

Exclude Run ID, extraction job ID, timestamps, evidence IDs, and display-only title/summary fields. This allows independent Runs to converge on the same pattern while preserving their separate occurrences.

Do not change the existing fingerprint algorithm in place. Introduce a versioned canonicalizer and migration/backfill strategy. During rollout, avoid mixing fingerprint versions in one unique namespace.

Concurrency protocol:

1. Extract candidate records outside long-lived row locks.
2. At persistence, acquire a transaction-scoped lock for the canonical owner/Agent/fingerprint key, or rely on a matching unique constraint as the final arbiter.
3. Re-read the canonical Experience after a uniqueness conflict.
4. Insert the ExperienceOccurrence and its evidence references in the same transaction.
5. Commit occurrence, evidence, Run Event, Audit Event, and extraction-job transition atomically.
6. If the lease fence or revocation check fails, roll back all staged rows.

A duplicate occurrence is a successful observation, not an extraction failure.

## 5. Deterministic quality policy

Quality assessment must be explainable and must not pretend to be statistically calibrated before there is a labeled evaluation corpus.

Initial signals may include:

- evidence integrity: all references resolve and hashes match
- evidence coverage: required event categories are present for the claimed pattern
- detail completeness: required allowlisted fields are present and schema-valid
- recurrence: number of distinct source Runs, not raw event count
- source diversity: distinct evidence source types where relevant
- contradiction flags: conflicting outcomes or incompatible details across occurrences

The assessment returns a score plus named signals and a policy version. Do not silently overwrite `Experience.confidence`. Thresholds for candidate promotion must be established against a labeled dataset and reviewed before becoming enforcement rules.

## 6. Lifecycle and candidate gate

- `pending_review`: new canonical Experience awaiting human review.
- `accepted`: human-reviewed canonical pattern; new occurrences may add provenance but cannot mutate approved content.
- `rejected`: remains rejected when new matching occurrences arrive; record the new observations without silently reopening.
- `archived`: remains archived; reactivation requires an explicit, audited human action.

Skill Candidate creation is a separate workflow. Minimum gate:

1. Experience status is accepted.
2. Current assessment matches the current Experience version and content hash.
3. Evidence integrity is verified.
4. The configured recurrence and quality policy passes.
5. A human explicitly approves candidate creation.

A candidate is not a Skill, is not executable, and does not change Agent configuration. Publication and installation require a later independent evaluation and authorization workflow.

## 7. Migration and rollout order

1. Add occurrence table and nullable evidence occurrence link.
2. Backfill one occurrence per existing Experience using its origin Run and extraction job.
3. Backfill evidence references to the matching occurrence and verify counts/hashes.
4. Make evidence occurrence link non-null; add new occurrence-scoped uniqueness and indexes.
5. Deploy occurrence-aware evidence reads and writes.
6. Add versioned fingerprint canonicalization and exact dedup under transaction-level concurrency control.
7. Add append-only ExperienceAssessment and deterministic policy evaluator.
8. Add read-only quality signals to the owner UI/API.
9. Only after measured quality and review outcomes, implement the Skill Candidate gate.

Every migration must have a tested downgrade. Do not combine schema backfill, dedup behavior change, and candidate promotion in one deployment.

## 8. Acceptance criteria

- Two different Runs with the same owner, Agent, type, and normalized details resolve to one canonical Experience and two distinct occurrences.
- Each occurrence retains its own evidence; a reference from one Run cannot validate against another Run.
- Concurrent workers producing the same fingerprint create no duplicate canonical Experience and lose no occurrence.
- A retry of the same extraction job creates neither duplicate Experience nor duplicate occurrence.
- Cross-owner, cross-Agent, and cross-organization deduplication is impossible.
- A new occurrence never changes accepted, rejected, or archived content/status implicitly.
- Assessment records are immutable and tied to the exact version/content hash/policy version.
- Extraction confidence is not presented as calibrated quality.
- No Skill is created, published, installed, or enabled by this phase.
- PostgreSQL migration, downgrade, concurrency, revocation-race, and evidence-integrity tests pass.

## 9. CE-1.2.1 implementation status

### Occurrence and Evidence ownership foundation

Implemented in migrations `0024_experience_occurrences` and `0025_evidence_occurrence`:

- Adds `experience_occurrences` with organization, canonical Experience, extraction job, source Run, source Agent, fingerprint, observation time, and creation time.
- Backfills one initial occurrence for every existing Experience.
- Adds a composite owner key on occurrence `(id, organization_id, experience_id)`.
- Adds `occurrence_id` to Evidence, backfills it from the matching organization-scoped Experience occurrence, refuses to enforce NOT NULL if any row remains unlinked, then adds a composite foreign key and occurrence-scoped source uniqueness.
- Extraction now writes Experience, Occurrence, Evidence, Run events, and extraction audit data in the same transaction.
- Evidence reads resolve the owning Occurrence, verify its organization and Experience, verify the referenced Run belongs to the recorded Agent, and then validate the exact Run/Event/Deliverable hash.
- Evidence API reads expose `occurrence_id` for traceability.

The current Experience creation model still produces one canonical Experience per extraction-job fingerprint. Cross-Run canonical deduplication is not enabled. Occurrences are therefore preserved without merging Experience content or review state. Quality Assessment and Skill Candidate workflows remain unimplemented.

The migrations and code changes have been committed to the Draft PR. CI run #974 passed on commit `1b925e4`, including PostgreSQL upgrade/check, the full pytest suite, Web build, Compose Smoke, and Desktop packaging. A follow-up CI step now exercises downgrade from `0025_evidence_occurrence` through `0024_experience_occurrences` to `0023_experience_foundation`, then upgrades to head and reruns `alembic check`. That migration round-trip is pending on the new workflow commit; it is not yet claimed as passed.
