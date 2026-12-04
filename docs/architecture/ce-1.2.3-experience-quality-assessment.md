# CE-1.2.3 Experience Quality Assessment

Status: Assessment ORM, read schema, and migration 0030 implemented on PR #30; evaluator, write/read service, API, and PostgreSQL migration/immutability tests remain pending.
Parent: CE-1 Capability Evolution Engine
Depends on: CE-1.2.2.2 versioned canonical Experience, immutable Occurrence observations, and occurrence-scoped Evidence

## 1. Goal and non-goals

CE-1.2.3 introduces a reproducible, explainable assessment of whether an accepted Experience is sufficiently supported to be considered for a future Skill Candidate workflow.

It does not:
- reinterpret extractor `confidence` as quality or probability;
- use an LLM score as an authoritative decision;
- mutate Experience content, status, review decision, or version;
- automatically create, approve, publish, install, or enable a Skill;
- claim statistical calibration before a labeled evaluation corpus exists.

Assessment is advisory evidence. Human review remains a separate governance decision.

## 2. Domain boundaries

Keep four concepts distinct:

1. **Evidence integrity**: whether each stored reference still resolves to the exact source occurrence and its recorded hash.
2. **Assessment**: a deterministic, versioned evaluation of evidence coverage and pattern quality at a point in time.
3. **Experience review**: the human-owned lifecycle decision on the canonical Experience.
4. **Skill Candidate gate**: a later, separately authorized workflow that may consume an eligible assessment.

A high score cannot compensate for invalid evidence. Invalid or unverifiable evidence is a hard integrity failure, not merely a low weighted score.

## 3. Immutable assessment record

Add an append-only `experience_assessments` table in a dedicated migration. Proposed fields:

| Field | Contract |
|---|---|
| `id` | UUID primary key |
| `organization_id`, `experience_id` | Tenant and canonical Experience scope |
| `experience_version` | Exact Experience version assessed |
| `content_hash` | Exact canonical content hash assessed |
| `assessment_schema_version` | Shape/version of the assessment payload |
| `scoring_policy_version` | Deterministic policy identifier, e.g. `ce1-quality-v1` |
| `assessment_hash` | SHA-256 of canonical assessment inputs and outputs |
| `score` | Integer 0–100; diagnostic index, not probability |
| `dimension_scores_json` | Per-dimension raw values and normalized scores |
| `signals_json` | Explainable positive, negative, missing, and contradictory signals |
| `evidence_snapshot_json` | Bounded IDs, hashes, source types, occurrence IDs, and verification outcomes |
| `integrity_status` | `verified`, `incomplete`, or `failed` |
| `assessed_by_type`, `assessed_by_id` | System policy identity or authorized human assessor |
| `assessed_at` | Assessment timestamp |

The row is immutable after insertion. Reassessment creates a new row; it never updates an earlier result. Enforce tenant/Experience consistency with a composite foreign key where the existing schema supports it. Add a unique idempotency key over the exact assessment target and policy tuple, or equivalent conflict-safe insertion semantics, so retries do not create duplicate identical assessments.

An assessment is current only when all of the following match the live Experience: organization, Experience ID, Experience version, content hash, and scoring policy version. A newer Occurrence does not silently rewrite an earlier snapshot; it makes a fresh assessment necessary because the evidence population changed. The assessment must therefore also bind a deterministic Occurrence-set digest (sorted Occurrence IDs plus observation hashes) into its input snapshot and assessment hash.

## 4. Deterministic scoring policy v1

The evaluator must be a pure domain function: no database calls, network calls, model calls, wall-clock dependencies, or mutable global policy. It accepts validated canonical inputs and returns a versioned result.

Proposed diagnostic dimensions:

| Dimension | Weight | Measurement |
|---|---:|---|
| Evidence integrity | 30 | All included references resolve and match their recorded source hashes |
| Evidence coverage | 20 | Required source/event categories for the Experience type are present |
| Detail completeness | 20 | Required allowlisted pattern fields and observation fields are present and schema-valid |
| Independent recurrence | 20 | Distinct source Runs, with bounded diminishing returns |
| Source diversity | 10 | Distinct relevant evidence source types, not raw event volume |

The weighted score is a transparent engineering index only. It is not a confidence probability, model accuracy estimate, or promotion guarantee. Store raw counts and normalized component scores so the score can be independently recomputed.

Policy v1 must:
- count distinct Occurrence/Run identities, never event count as recurrence;
- cap every input collection and reject malformed or out-of-scope records;
- define required evidence categories by Experience type in versioned constants;
- report missing evidence separately from contradictory evidence;
- detect incompatible terminal outcomes or mutually exclusive pattern attributes across Occurrences;
- never let duplicate evidence refs or repeated events inflate recurrence/diversity;
- produce stable output for identical canonical inputs, independent of row ordering.

Do not turn the proposed weights into enforcement thresholds until they are tested against a human-labeled dataset. Record the policy version on every result so future policies can coexist without rewriting history.

## 5. Integrity and contradiction rules

- A missing source row, wrong tenant/Run/Agent binding, or source-hash mismatch yields `integrity_status=failed`.
- A source that cannot be checked due to a supported temporary verifier limitation yields `incomplete`, never `verified`.
- A valid but insufficient evidence set may be `verified` with low coverage/completeness scores.
- Contradictory observations are explicit negative signals. They must not be averaged away by recurrence.
- Evidence verification is performed against the owning Occurrence, preserving the existing rule that one Run's reference cannot be verified against another Run.
- The assessment snapshot stores only bounded identifiers, hashes, source types, and normalized signal values. Do not copy prompts, raw event payloads, tool inputs/outputs, or deliverable bodies.

## 6. Eligibility is not promotion

The future Skill Candidate gate may require, at minimum:

1. Experience status is `accepted`.
2. The assessment is current for the exact Experience version/content hash and Occurrence-set digest.
3. `integrity_status=verified`.
4. No unresolved contradiction signal exists.
5. The policy's measured quality and recurrence criteria pass.
6. A human explicitly approves Candidate creation through a persisted, auditable action.

CE-1.2.3 implements assessment only. It must not implement Candidate creation or Skill promotion as a side effect. Candidate creation, evaluation, approval, release, and installation remain separate state transitions with separate authorization.

## 7. API and service contract

Initial API surface should be owner-scoped and read/write-minimal:

- `POST /organizations/{organization_id}/experiences/{experience_id}/assessments`: request a deterministic assessment; idempotent for the same Experience version, Occurrence-set digest, and policy version.
- `GET /organizations/{organization_id}/experiences/{experience_id}/assessments`: list immutable assessment history.
- `GET /organizations/{organization_id}/experience-assessments/{assessment_id}`: fetch one assessment.

The service must use the existing human principal and Agent scope checks. Organization administrators must not bypass owner scoping. Do not expose a generic endpoint that accepts caller-supplied scores, dimension values, evidence verification status, or policy version. The server chooses an enabled policy version and computes all values from persisted source records.

A synchronous first implementation is acceptable only if bounded by a strict maximum Occurrence/evidence count and predictable query budget. If that limit is exceeded, create a durable assessment job in a later phase rather than running unbounded work in an API request.

## 8. Implementation sequence and acceptance

1. Add pure input/output schemas and canonical hash helper with golden vectors. (Read schema added; pure evaluator and hash contract remain pending.)
2. Add immutable ORM model and Alembic migration, including constraints/indexes and downgrade. (ORM and migration 0030 added; database execution and downgrade validation remain pending.)
3. Implement bounded evidence snapshot loading and occurrence-set digest.
4. Implement pure deterministic scoring and contradiction detection.
5. Add owner-scoped assessment service and API routes; no caller-supplied scoring data.
6. Add unit, service, API authorization, PostgreSQL immutability/idempotency, and migration round-trip tests. (Metadata/schema tests authored; PostgreSQL tests remain pending.)
7. Update system status and architecture docs after each implementation slice.

Acceptance requires:
- identical inputs produce byte-identical assessment hashes and equivalent scores;
- input ordering and duplicate evidence do not change the result;
- changing Experience version/content hash, Occurrence set, or policy version makes the old assessment non-current;
- invalid evidence fails closed and cannot be offset by other dimensions;
- assessments cannot be updated through ORM/service/API paths;
- cross-owner, cross-Agent, and cross-organization reads/writes are rejected;
- concurrent identical requests produce one logical assessment;
- downgrade/upgrade round-trip preserves the pre-existing CE-1.2.2.2 schema and data;
- no Skill Candidate, Skill, Agent grant, or runtime configuration is created or changed.

## 9. Explicitly deferred

- LLM-based semantic assessment or clustering;
- learned weights and probabilistic calibration;
- automatic assessment scheduling and re-assessment workers;
- Candidate generation and Skill release/promotion;
- cross-Agent sharing or organization-wide Experience pooling.


## 10. CE-1.2.3.1 persistence implementation

Migration `0030_experience_assessments` adds an immutable assessment snapshot table. It binds each row to the exact Experience version, canonical content hash, Occurrence-set digest, assessment schema version, and scoring policy version. A composite foreign key binds `experience_id` and `organization_id` together, preventing cross-tenant association. A unique target/policy constraint provides the database idempotency boundary for repeated identical assessment requests.

The table stores the deterministic score, dimension breakdown, explainable signals, bounded evidence snapshot, integrity status, and assessor provenance. Check constraints bound versions, hashes, score range, integrity status, and assessor type. A PostgreSQL trigger rejects UPDATE operations. Parent Experience retention may still cascade-delete its assessment history; this is not an externally immutable ledger.

The ORM model and read-only Pydantic schema are present. No assessment creation service, API, scoring evaluator, or automatic Skill Candidate action is included in this slice. Metadata/schema tests are authored but have not been executed against PostgreSQL or the repository test suite.


## 11. CE-1.2.3.2 deterministic evaluator implementation

Module `orgos_api.experience_assessment` provides a pure deterministic assessment function and bounded occurrence/evidence snapshot builder. The snapshot is canonicalized, sorted by stable identifiers, exact duplicate rows are collapsed, conflicting duplicate identifiers fail closed, duplicate source Run identities are rejected, and evidence references outside the assessed occurrence set are rejected.

The evaluator verifies the observation hash against its schema version, checks evidence source-hash shape and trusted internal verification status, computes five weighted dimensions (coverage 30%, information completeness 20%, independent recurrence 20%, source diversity 10%, consistency 20%); final score uses explicit integer half-up rounding, and emits contradiction signals for mismatched outcomes, conflicting terminal events, and conflicting hashes for the same source identity. Failed evidence integrity hard-zeros the score; incomplete evidence remains visibly incomplete and cannot be treated as verified.

This is a pure evaluator, not yet a database verifier or API. Verification status is an internal trusted input, never a client field. The next slice must load source records under owner/Agent/organization authorization and derive verification status through source adapters before calling this function. Unit tests are authored but have not been executed.


The information-completeness dimension counts six required observation fields and four bounded count/truncation metadata fields. Missing optional metadata lowers this dimension rather than silently receiving full credit; malformed metadata is rejected.


A conflict where the same source identity is represented by multiple source hashes is classified as failed evidence integrity (and therefore hard-zeros the score), not merely as a soft consistency warning. Any scoring-weight or scoring-rule change requires a new `scoring_policy_version`; historical assessment hashes remain bound to the policy version used at creation.


## 12. CE-1.2.3.3 verified snapshot loader

A bounded assessment snapshot loader now queries Occurrences and EvidenceRefs under the exact Experience and organization scope, additionally pinning the Experience source Agent. It rejects empty/oversized occurrence sets, caps occurrence rows at 500 and evidence references at 2,000, and rejects legacy occurrences without a verifiable observation hash.

Source verification is batched: current Runs, Run Events, and Deliverables are loaded in bounded ID sets, then compared with each immutable reference's owner/run linkage and recorded hash. Unsupported `agent_tool_call` references fail closed. The route-level Experience read path now imports the same shared verifier, avoiding a second, divergent implementation.

This slice returns trusted internal verification statuses but does not yet invoke the scorer, persist assessments, or expose assessment endpoints. Unit tests are authored and remain unexecuted.
