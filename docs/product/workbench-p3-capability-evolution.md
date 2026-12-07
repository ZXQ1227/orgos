# P3 — Capability Evolution Center

## Status

- Phase: P3 planning baseline and first implementation slice.
- Parent: merged P2.4 baseline `e8db5bbf35151b4b7a3644fa05627dc5450b649c`.
- Branch: `workbench/p3-capability-evolution`.
- This document separates existing CE foundations from P3 Workbench delivery. Existing backend foundations are not evidence that the complete P3 product workflow is available.

## Objective

Turn Agent work into governed, reusable capability assets through a traceable loop:

`Task / AgentRun → Experience → Evidence verification → Assessment → Skill Candidate → Evaluation → Human approval → Skill Release → authorized Runtime use → outcome feedback`

Memory is a separate context-retrieval asset in this loop. It can inform execution, but it is not evidence of competence and does not grant permissions.

## Confirmed design decisions

- Experience default owner: `user_agent`.
- Evidence retention: `reference` only. Persist source identifiers, source hashes and bounded metadata; do not copy source payloads.
- Capability ownership: `hybrid`, supporting Agent-private and organization-shared capability assets.
- Governance: `individual`, with explicit accountable owners and decisions.
- Role requirements, Agent capability records and Role-Agent match snapshots remain separate concepts.
- Skill publication, Memory visibility and capability sharing never grant Tool permissions, Runtime authority, budget, or approval.

### Existing implementation discrepancy requiring controlled migration

The current CE-1 Experience schema derives ownership from the original human Run delegation (`owner_issuer + owner_subject_id + owner_actor_type`) and restricts reads/decisions to that human owner and source-Agent scope. The confirmed target decision is `user_agent` ownership. P3 must not silently claim these are equivalent.

The first Workbench slice will respect the current server-side ownership checks and expose no broader access. A dedicated migration/ADR slice must define:
- the stable `user_agent` owner identifier and its organization/Agent scope;
- how the original human remains recorded as creator/consenting principal;
- how existing human-owned Experiences and Candidates are mapped without losing provenance;
- how private, Agent-private and organization-shared access are enforced;
- whether ownership transfer is allowed (default: no implicit transfer).

Until that migration is implemented and tested, the existing CE-1 ownership behavior remains authoritative for existing records.

## P3 work items

| ID | Work item | Function / user value | Normative rules | Main impact |
|---|---|---|---|---|
| P3.0 | Domain contract and migration boundary | Align CE-1/CE-2 foundations with the confirmed CE-1 ownership and governance decisions | No silent owner conversion; immutable provenance; reference-only evidence; no permission side effects | Domain model, migrations, auth, audit, worker |
| P3.1 | Capability Evolution Center | One Workbench entry for Experiences, assessments, Candidates, policies and evolution status | Organization context is explicit; only server-authorized records appear; counts are derived from returned data; no fabricated capability score | Web navigation, API read models, Experience/Candidate services |
| P3.2 | Experience & Evidence workspace | Review extracted experiences, source occurrences, evidence integrity and immutable assessments | Experience lifecycle: pending_review → accepted/rejected → archived; version-checked decisions; evidence references re-resolved and hash-verified; missing/mismatch fails closed | Experience API, assessment snapshots, evidence resolver, audit |
| P3.3 | Memory foundation | Store facts/preferences/procedures/context needed for future context assembly | Explicit owner and scope; source reference; status/expiry; conflict handling; no raw sensitive payload copying; retrieval respects org/Agent/user boundary; Memory does not prove capability | New domain model, migration, API, retrieval/context assembly, privacy, deletion/retention |
| P3.4 | Skill Candidate governance | Review and evaluate reusable procedure proposals | Candidate is inert; exact source Experience/Assessment/policy hashes are immutable; evaluation and approval are distinct; revisions invalidate old evaluation; human decisions are reasoned and audited | Candidate models/services, evaluator, policy registry, review UI, audit |
| P3.5 | Skill Release & Runtime integration | Publish immutable Skill versions and make them discoverable to eligible Agents | Release is separate from Candidate approval; package is immutable/versioned; allowlist and explicit Agent assignment; Tool grants remain independently governed; rollback/revoke supported | Skill registry/package format, Agent config, discovery, Runtime, Sandbox, approvals |
| P3.6 | Capability evolution & sharing | Turn validated outcomes into Agent-private or organization-shared capability records | Hybrid ownership; private by default; organization sharing requires explicit decision; capability proficiency requires evidence; role fit is advisory; no automatic permission changes | AgentCapability, Role matching, organization governance, dispatch |
| P3.7 | Feedback, audit and quality loop | Measure reuse, success, failure and stale assets; feed results back into future assessments | Every outcome links to a Skill/Memory version and Run; no one-shot success promotion; revoke/deprecate when evidence degrades; immutable history | Execution events, analytics, audit, operations inbox |

## Lifecycle and rule definitions

### Experience
`captured → pending_review → accepted | rejected → archived`

- Extraction is asynchronous, idempotent and based on an allowlist of structured Run metadata.
- Acceptance means the learning artifact is reviewable and eligible for assessment, not that it is a Skill.
- Archive requires a reason and expected version.
- Rejected or archived Experience cannot produce a new Candidate.
- Evidence is reference-only and revalidated when read/assessed.

### Assessment
- Deterministic, immutable and bound to Experience version, content hash, occurrence-set hash, evidence snapshot and scoring policy version.
- A numeric score is not a permission or publication decision.
- Missing evidence yields incomplete; source mismatch yields failed integrity.
- Candidate creation must re-check the exact current snapshot in one transaction.

### Skill Candidate
`draft → in_review → approved_for_evaluation → evaluated → approved/rejected`

- Candidate content is bounded declarative data, not executable code.
- Tool codes are references, never grants.
- Candidate creation is an explicit human action and requires an approved organization policy.
- Policy author and approver must be different humans.
- Evaluation is bound to an immutable Candidate revision and evaluator version.
- Evaluation pass does not publish; approval does not install.

### Skill Release
`approved Candidate → packaged immutable Skill version → explicitly assigned Agent(s) → deprecated/revoked`

- No automatic release from score or Candidate approval.
- Runtime only loads explicitly released, permitted Skill versions.
- Skill cannot expand Tool Grants or bypass Runtime approvals.
- Revoke must prevent future discovery/use and be auditable; in-flight execution behavior follows Runtime cancellation/revocation policy.

### Memory
- Types: fact, preference, procedure, context.
- Scopes: Agent-private, user-private, organization-shared, task/session.
- Every record carries owner, scope, source reference, created/updated time, status and optional expiry.
- Context/session memory expires by default; promotion to long-lived memory requires explicit policy and evidence.
- Contradictions are represented as competing versions or supersession, not silent overwrite.
- Sensitive source payloads are not copied merely to make retrieval convenient.
- Retrieval must apply authorization before ranking; vector similarity is never an authorization check.

## P3.1 first delivery slice

1. Add a first-class `/capabilities` Workbench entry.
2. Provide an organization-scoped read surface for owner-authorized Experiences and existing Skill Candidates.
3. Display lifecycle status, source Agent, evidence/assessment presence, candidate status and provenance references.
4. Link each record to its owning detail/review surface.
5. Keep all mutations in the existing authoritative Experience/Policy/Candidate APIs.
6. Do not introduce Memory tables, Skill package execution or capability grants in this slice.

## Existing foundations found in the repository

- CE-1 Experience extraction worker, idempotent extraction jobs, Experience records and reference-only Evidence references.
- Owner-scoped Experience list/detail/decision/archive APIs.
- Immutable deterministic Experience assessments and snapshot/hash verification.
- Skill Candidate creation from accepted Experience + exact Assessment + approved policy.
- Organization-scoped Candidate policy administration with separate-human approval and disable history.
- AgentCapability registry and Role capability requirements from the Workbench/Dispatch work.

## Gaps confirmed by source inspection

- No Memory model, migration, API, retrieval integration or Workbench surface exists in the current P2.4 merge baseline.
- Skill Candidate creation exists, but a complete Candidate list/detail/review/evaluation workflow is not yet exposed as a complete Workbench product flow.
- No Skill Release/package registry, installation, explicit Agent assignment or Runtime discovery path is present in this baseline.
- No unified Capability Evolution Center page exists.
- Existing Experience ownership is human-delegation based and must be reconciled with the confirmed `user_agent` owner decision before changing visibility semantics.
- P2.4 latest CI run #47728544272 completed with Python Ruff failure (UP017 in `tests/test_operations_inbox.py`); Web, Desktop and Compose jobs passed. This small lint defect must be corrected and revalidated on the P3 branch before treating the baseline as clean.
- Browser-level P0–P2 acceptance remains open.

## Cross-cutting impact and acceptance

| Area | Required controls |
|---|---|
| Domain / DB | Versioned records, immutable revisions/decisions, FK and organization constraints, migration downgrade/re-upgrade |
| API / Service | Server-side owner checks, org isolation, bounded pagination, expected-version concurrency |
| Runtime | Explicit Skill allowlist; no permission or approval bypass; revocation behavior tested |
| Security | Current identity/revocation checks; private records remain private even for org admins; no cross-org existence leakage |
| Evidence | Reference-only, source resolution and hash verification, no sensitive payload duplication |
| Audit | Actor, action, source version/hash, reason, timestamp and resulting version |
| Web | Organization switch clears stale data; loading/error/empty states; responsive layout; deep links preserve context |
| Tests | Unit, API authorization, cross-org, cross-owner, PostgreSQL concurrency, migration round-trip, Runtime E2E and browser acceptance |

## Delivery order

- P3.0: publish this contract and reconcile the owner-model discrepancy.
- P3.1: Capability Evolution Center read surface.
- P3.2: Experience detail, evidence and assessment review.
- P3.3: Memory data foundation and retrieval integration.
- P3.4: Candidate lifecycle and evaluation governance.
- P3.5: immutable Skill Release and Runtime discovery.
- P3.6: hybrid capability ownership and controlled sharing.
- P3.7: measured feedback loop, audit and quality operations.

Do not mark P3 complete based only on the dashboard or on existing backend foundations. P3 acceptance requires a real end-to-end loop from completed Run through verified Experience, Candidate review/evaluation, immutable Skill Release, authorized Runtime use and outcome feedback.


## P3.2 — Experience review and evidence workspace

The Capability Evolution Center now exposes the existing authoritative Experience lifecycle operations:

- Pending Experience can be accepted or rejected by its authorized human owner.
- Rejection requires a non-empty reason at both request-schema and service boundaries; acceptance may include an optional reason.
- Every decision uses `expected_version`; stale versions fail with HTTP 409 and do not overwrite newer state.
- Accepted Experience can generate or retrieve an immutable deterministic assessment snapshot.
- Assessment views show score, integrity status, assessment timestamp and dimension scores.
- Accepted or rejected Experience can be archived with a required reason and expected version. Archive preserves evidence and historical assessments.
- Evidence is displayed as source references and hashes only. API detail reads verify that the referenced source still belongs to the source Run and matches the recorded hash; invalid references fail closed.

The Workbench remains a presentation and interaction layer. Authorization, ownership, state transitions, version checks, audit events and immutable assessment persistence remain server-authoritative.

### P3.2 acceptance checks

- Accept/reject only from `pending_review`.
- Reject requires a reason; blank reasons are rejected by both API schema and service.
- Stale decision/archive versions return 409.
- Assessment only follows accepted Experience and remains bound to its exact version/content/evidence snapshot.
- Archive is not deletion and does not erase evidence or assessments.
- Browser acceptance must verify action permissions, mutation errors, stale-version conflicts, and that org switching does not leak prior organization data.
