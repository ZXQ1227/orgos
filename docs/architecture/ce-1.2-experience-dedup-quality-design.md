# CE-1.2 Experience Deduplication & Quality Governance

Status: CE-1.2.2 canonical identity/occurrence runtime and CE-1.2.3 deterministic assessment persistence/API implemented on PR #30. CI #1081 passed on `d382d579318cdf89575a7d116a9ace56f78fd6df`, including PostgreSQL integration, migration round-trip, full pytest, Compose Smoke, Web, and Desktop. CE-1.2.3.6 route permission regression guard is committed at `c709ba18bdaf08e646fdfa756f372f8c21aa8b1b`; CI #1084 is pending. Skill Candidate workflow remains design-only.
Parent: CE-1 Capability Evolution Engine
Scope: exact deduplication, provenance-preserving observations, deterministic quality assessment

## 1. Problem statement

Legacy CE-1 v1 computes a deterministic fingerprint from organization, owner, Agent, experience type, and normalized details. Its database uniqueness constraint is scoped to `(extraction_job_id, fingerprint)`. Because one extraction job belongs to one Run, the same v1 fingerprint can still be inserted by a later Run. CE-1.2 introduces a separate v2 namespace without rewriting or merging these historical rows.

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

Fingerprint v2 is computed from a canonical, normalized pattern payload:

- experience type
- terminal Run outcome
- sorted, deduplicated allowlisted tool codes

Organization, owner issuer/subject/actor type, and source Agent are not hashed into the pattern digest. They are explicit columns in the canonical identity tuple and the v2-only unique index. Exclude Run ID, extraction job ID, timestamps, evidence IDs, counters, event ordering, and display-only title/summary fields from the pattern digest. Run-specific counters and event sequences belong to the immutable Occurrence observation. This allows independent Runs in the same owner/Agent namespace to converge on the same pattern while preserving their separate occurrences.

Do not change the existing fingerprint algorithm in place. Introduce a versioned canonicalizer and migration/backfill strategy. During rollout, avoid mixing fingerprint versions in one unique namespace.

Concurrency protocol:

1. Extract candidate records outside long-lived row locks.
2. At persistence, acquire a transaction-scoped lock for the canonical owner/Agent/fingerprint key, or rely on a matching unique constraint as the final arbiter.
3. Re-read the canonical Experience after a uniqueness conflict.
4. Insert the ExperienceOccurrence and its evidence references in the same transaction.
5. Commit occurrence, evidence, Run Event, Audit Event, and extraction-job transition atomically.
6. If the lease fence or revocation check fails, roll back all staged rows.

A duplicate occurrence is a successful observation, not an extraction failure.

## 4.1 CE-1.2.2 canonical identity contract

The first cross-Run dedup implementation must make the uniqueness namespace explicit rather than relying on a globally unique hash whose scope is implicit.

Canonical identity is the tuple:

`(organization_id, owner_issuer, owner_subject_id, owner_actor_type, source_agent_id, experience_type, fingerprint_version, fingerprint)`

All identity fields are non-null and compared exactly. The source Agent remains part of identity: two Agents owned by the same subject do not silently share operational experience. The owner is the existing authenticated subject tuple, not a display name or a client-supplied label.

Fingerprint v2 is a versioned SHA-256 over a canonical JSON payload containing only the allowlisted, normalized pattern semantics and experience type. It excludes organization/owner/Agent identity because those are explicit columns in the unique key; it also excludes Run/job IDs, timestamps, evidence IDs, and presentation-only title/summary. The algorithm identifier is persisted with both canonical Experience and each Occurrence. Existing v1 fingerprints remain readable and are not rewritten in place.

The v2 rollout prerequisites were completed before the CE-1.2.2.2 write path was enabled: deterministic normalization, golden vectors, explicit fingerprint versioning, and a v2-only uniqueness namespace. A v2 digest must never be compared with a v1 digest as though they shared a namespace. Any ambiguous or conflicting legacy rows remain separate and are surfaced for explicit reconciliation; migration must not guess that two historical rows are equivalent.

### CE-1.2.2.3 observation schema versioning

Migration file `0027_occurrence_observation_version.py` (Alembic revision `0027_obs_schema_v1`) adds a non-null `observation_schema_version`. Historical rows are marked version 0 because their payload is copied verbatim from legacy `Experience.details_json`; their hash remains null. New extraction writes use schema version 1 and calculate `observation_hash` over both the version number and normalized payload. This prevents a future schema change from silently sharing the same hash namespace with older representations. Version 0 does not imply the old payload was normalized or independently validated.

### CE-1.2.2.2 occurrence observation storage

The additive migration `0026_occurrence_observations` adds `observation_json` and nullable `observation_hash` to `experience_occurrences`. Existing occurrences are backfilled from their paired Experience `details_json` without rewriting historical Experience rows or inventing a hash for legacy payloads. The JSON column is then made non-null. Legacy hashes remain null until an explicit, versioned backfill is designed.

New extraction writes pass the existing deterministic extractor details through `normalize_occurrence_observation()`, which accepts only the fixed observation keys and validates non-negative integer counters and bounded strings. It accepts up to 10,000 input tool codes and 100,000 event types, stores at most 256 sorted distinct tool codes and the first 500 event types, and records original counts plus explicit truncation flags. High-volume Runs therefore produce a bounded observation rather than failing merely because the display summary exceeds its storage cap. The version-bound canonical SHA-256 of that normalized observation is stored separately. Legacy Experience `details_json` remains intact for compatibility; new v2 writes store only pattern semantics on Experience and Run-specific details on Occurrence.

Migration `0028_occurrence_guard` adds a database check requiring version 0 rows to have no hash and versioned rows to have a 64-character hash. A PostgreSQL trigger rejects every UPDATE to an occurrence, protecting source identity, observation payload, schema version, and hash from mutation. DELETE remains available for explicit retention and parent-record cascade deletion; this is intentional and means append-only does not mean undeletable. The occurrence payload remains an allowlisted operational summary, not an immutable event ledger. Evidence references remain the authoritative source links and are independently verified against the source Run/Agent and current source hashes. Legacy observation-hash backfill remains deferred.

### CE-1.2.2.2 canonical v2 write path

The Worker now uses extractor version `ce1-deterministic-v2`. It computes the v2 fingerprint only from normalized experience type, terminal outcome, and sorted distinct allowlisted tool codes. The Experience stores this pattern payload and a pattern-derived content hash; run counters, event sequence, and other observation details are stored on the immutable Occurrence.

Persistence uses PostgreSQL `INSERT ... ON CONFLICT DO NOTHING` against the v2 partial unique index, then reads and locks the canonical row. A content-hash mismatch fails closed. On conflict, the existing Experience's title, summary, status, version, and review decision are not updated.

Occurrence insertion is also idempotent across extractor jobs for the same immutable Run. The Worker uses the database uniqueness constraints as the arbiter, then re-reads the existing occurrence and requires an exact match of fingerprint version, fingerprint, observation schema version, and observation hash. Evidence references are inserted with conflict-safe semantics and re-read; organization, Experience, source hash, and source event type must match. A conflicting occurrence or evidence record aborts the transaction. Duplicate occurrence replay does not emit a second `experience.record_created` or `experience.record_observed` event.

A PostgreSQL integration test now exercises two concurrent Runs converging on one Experience, independent Run occurrences and evidence, a later observation preserving an accepted review state, a second extraction job replaying the same Run without duplicating its occurrence/evidence, stale completed-job replay as a no-op, and a canonical content-hash conflict rolling back all staged writes. These tests are authored but not yet executed in CI. The implementation is not considered validated until Ruff, migration checks, the complete pytest suite, PostgreSQL concurrency tests, and Compose Smoke pass on the same commit.

### CE-1.2.2.1 implementation boundary

An isolated pure-function module now exists at `services/api/src/orgos_api/experience_fingerprint.py`. It defines `FINGERPRINT_VERSION = 2`, deterministic canonical JSON/SHA-256 helpers, strict normalization of the allowlisted pattern fields (`experience_type`, terminal `outcome`, sorted/deduplicated `tool_codes`), and the owner-scoped identity tuple including `owner_actor_type` and fingerprint version. Golden tests pin a known v2 digest and cover order independence, duplicate tool-code elimination, unsupported values, non-normalized payload rejection, and owner identity validation.

The v2 canonicalizer is now used by the deterministic extractor and persistence service. New extraction jobs use the `ce1-deterministic-v2` namespace and persist versioned canonical Experience records plus immutable Run-specific Occurrence observations. Existing v1 records remain readable and are not rewritten or merged. The remaining gate is validation of the full PostgreSQL concurrency/replay suite and migration round-trip on one CI head.

### Current extractor compatibility and v2 semantic split

Code inspection of `ce1-deterministic-v1` establishes an important compatibility fact: its current fingerprint input already includes `organization_id`, `owner_issuer`, `owner_subject_id`, `source_agent_id`, `experience_type`, and the entire `details_json`. It does not include `owner_actor_type`. Its content hash includes title, summary, and all details. Therefore the v2 contract above is a deliberate new namespace, not a description of the existing v1 implementation. Do not reinterpret or rewrite stored v1 hashes.

For the current execution/failure extractor, the implemented v2 boundary is:

| Data | Canonical Pattern | Run Occurrence |
| --- | --- | --- |
| `experience_type` | Included | Repeated as a reference/context field only |
| terminal outcome (`completed`, `failed`, `cancelled`, `rejected`) | Included | Also recorded as the observed outcome |
| distinct tool codes | Sorted, deduplicated set included | Exact observed list/count may be retained separately |
| event type sequence | Not included in raw order | Allowlisted sequence or bounded histogram retained as observation |
| attempt count | Excluded | Included |
| retry event count | Excluded | Included |
| failed tool event count | Excluded | Included |
| Run/job/Agent IDs, timestamps, evidence IDs | Excluded | Stored only in their existing occurrence/evidence identity fields |
| title and summary | Deterministic presentation derived from canonical pattern, not fingerprint inputs | Not used as identity |

The v2 canonical content hash must cover only the normalized pattern payload. The occurrence observation hash must cover only its allowlisted observation payload. The Experience row must no longer treat run-varying counters as canonical `details_json`; the occurrence schema needs an explicit bounded `observation_json` plus `observation_hash` (or an equivalently immutable structured representation) before v2 writes are enabled. Do not store raw event payloads, prompts, tool inputs/outputs, or deliverable bodies in either structure.

Because the current extractor's `details_json` is observation-heavy, a safe rollout requires an additive migration and dual-read period: preserve v1 Experience content and hashes; add versioned fingerprint metadata and occurrence observation fields; write v2 only after deterministic normalization and golden vectors exist; never merge legacy v1 rows automatically. Existing v1 Evidence references remain attached to their original Occurrences.

### Conflict and retry semantics

- A matching canonical identity with matching semantic content resolves to the existing Experience and appends a new Occurrence plus its Evidence.
- A matching identity with a different semantic content hash is a hard conflict. Do not update canonical content, status, version, confidence, or review metadata. Persist a bounded, non-sensitive conflict record only if its schema and audit policy are approved; otherwise fail the extraction transaction with a stable conflict code and preserve the extraction job's retry/failure semantics.
- Reprocessing the same extraction job is idempotent. The database must enforce one Occurrence per `(experience_id, source_run_id)` and one occurrence per `(extraction_job_id, fingerprint_version, fingerprint)`. A unique violation is handled by re-reading the exact row within the transaction, not by swallowing arbitrary integrity errors.
- Concurrent inserts use PostgreSQL `INSERT .. ON CONFLICT` against the canonical unique key, followed by a locked/re-read of the winning row and an exact semantic-content comparison. Application-level read-then-insert is not a concurrency boundary.
- Only a newly created canonical Experience receives initial `pending_review`. A duplicate observation never resets or otherwise changes an existing review state. `accepted`, `rejected`, and `archived` content and lifecycle fields remain untouched.
- The worker's current lease fencing, Run revocation lock, and identity revocation lock remain the commit boundary. Canonical upsert, Occurrence, Evidence, audit events, and extraction-job finalization commit atomically.

The v2 extractor now separates reusable pattern semantics from Run-specific observations as specified above. The pattern fingerprint covers normalized experience type, terminal outcome, and sorted distinct allowlisted tool codes; counters and event sequence remain in the versioned Occurrence observation. Cross-Run canonical upsert is implemented behind the v2 partial unique index. Do not treat this implementation as validated until the pending PostgreSQL concurrency and replay tests execute successfully on the same head.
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
- Assessment records are immutable and tied to the exact version/content hash/Occurrence-set digest/policy version.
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

New v2 writes now converge on an owner/Agent/type-scoped canonical Experience across Runs while retaining one immutable Occurrence and its Evidence per source Run. Historical v1 rows remain isolated and are not merged. Quality Assessment ORM/schema and persistence migration are implemented on PR #30; assessment evaluator/API and Skill Candidate workflows remain unimplemented.

The migrations and code changes have been committed to the Draft PR. CI run #974 passed on commit `1b925e4`, including PostgreSQL upgrade/check, the full pytest suite, Web build, Compose Smoke, and Desktop packaging. A follow-up CI step exercises downgrade from `0025_evidence_occurrence` through `0024_experience_occurrences` to `0023_experience_foundation`, then upgrades to head and reruns `alembic check`. The first execution exposed that the downgrade path assumed a constraint name rather than resolving the live constraint by columns. The first downgrade correction then exposed a second naming-convention issue: the ownership foreign key name also differed from the literal passed to Alembic. Downgrade now resolves both the occurrence-scoped unique constraint and the composite ownership foreign key by their actual constrained/referred columns through schema inspection. The corrected round-trip is pending CI and is not yet claimed as passed.

### CE-1.2.2.1 versioned fingerprint namespace migration

Alembic revision `0029_experience_fingerprint_v2` adds non-null `fingerprint_version` columns to Experience and Occurrence. Existing rows are assigned version 1 without rewriting their fingerprints or content hashes. The Experience table receives a PostgreSQL partial unique index over the full canonical owner/Agent/type/version/fingerprint tuple, restricted to version 2. This deliberately leaves legacy v1 duplicates intact and avoids speculative historical merges. Occurrence replay idempotency is enforced by a unique index over `(extraction_job_id, fingerprint_version, fingerprint)`; the previous non-unique lookup index is replaced. Both version columns are constrained to the supported values 1 and 2. New extraction jobs now write v2 through the CE-1.2.2.2 persistence path. Historical v1 records and jobs remain in the v1 namespace; no in-place rewrite or automatic merge is performed.


## CE-1.2.3.2 implementation status

The pure engine is implemented in `services/api/src/orgos_api/experience_assessment.py`. Policy `ce1-quality-v1` uses five dimensions: evidence coverage (30), information completeness (20), independent recurrence (20), source diversity (10), and consistency (20). The final weighted score uses integer half-up rounding. Six required observation fields and four count/truncation metadata fields contribute to information completeness.

Evidence verification is a strict trust boundary: the pure function accepts `verified`, `missing`, or `mismatch` from an internal caller, but it does not itself verify provider records. A source identity with conflicting source hashes is treated as failed integrity. Failed integrity hard-zeros the score; incomplete integrity is retained as incomplete and must not be interpreted as verified. This module is not exposed as an API and does not create Skill Candidates.

Tests added in `tests/test_experience_assessment_engine.py` cover deterministic output, ordering/deduplication invariance, changed snapshot hashes, integrity hard-fail, missing evidence, contradictions, conflicting source hashes, duplicate Run identity, and incomplete observation metadata. They are authored, not executed.
