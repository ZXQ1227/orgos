# P3.4.1 Skill Candidate Governance Baseline

## Status

- Phase: P3.4.1 baseline reconciliation
- Base: `main` at the time this branch was created
- Scope: inventory and transition-contract reconciliation only
- Runtime effect: none
- This document does not claim P3.3 Memory closure or authorize Skill Release / installation.

## 1. Existing implementation inventory

| Area | Present on main | Gap to close |
|---|---|---|
| Candidate persistence | Candidate, immutable Revision and append-only Decision models; tenant/source composite constraints; status checks | Verify PostgreSQL downgrade/re-upgrade and all immutability/concurrency invariants on the current CI head |
| Proposal contract | Bounded Pydantic proposal schema; canonical JSON and SHA-256; inert Tool references | Revalidate canonical hash and full schema at every persistence/read boundary; schema version migration policy |
| Eligibility | Explicit approved organization policy; deterministic Assessment and accepted Experience snapshot checks | Revalidate exact source snapshots at every command, not only creation; define source-drift invalidation semantics |
| Creation | Human-only creation, source/assessment/policy locking, organization-scoped idempotency, atomic Candidate + Revision + submitted Decision + audit | Creation currently enters `in_review` immediately; draft/save and explicit submit are not separate commands |
| Read API | Owner/organization/Agent-scoped list and detail; current revision hash verification; recent decision history | No revision-history endpoint, no full provenance projection, decision history is capped at 50 without pagination |
| Policy registry | Draft, distinct-human approval, disable, immutable decision history | Policy governance is separate from Candidate review; do not conflate policy approval with Candidate approval |
| Lifecycle writes | No Candidate revise/withdraw/supersede/reject/approve-for-evaluation command routes found in the current route registration | Implement explicit command service and transition guards |
| Evaluation | No Candidate evaluation aggregate, run registry or sandbox evaluation route found | Build isolated, reproducible evaluation before any approval-for-evaluation can be interpreted as executable eligibility |
| Workbench | Candidate list and status filter in Capability Evolution Center | No Candidate detail, revision diff, provenance/evidence view, evaluation report or decision actions |

## 2. Reconciled lifecycle contract

Candidate governance must keep four independent dimensions separate:

1. **Authoring state**: draft / submitted.
2. **Review state**: in_review / approved_for_evaluation / rejected / superseded.
3. **Evaluation state**: not_run / passed / failed / inconclusive / invalidated.
4. **Release state**: not part of P3.4. No Candidate command may create, publish, install or grant a Skill.

Proposed state transitions:

| Command | Allowed source state | Result | Required guard |
|---|---|---|---|
| Create draft | none | draft | Human author; accepted source snapshot; explicit approved policy; idempotency key |
| Revise | draft, rejected, or explicitly reopenable state | new immutable revision; Candidate remains draft | expected current revision; source and policy revalidation; prior revisions unchanged |
| Submit | draft | in_review | expected revision; full proposal schema/hash and provenance revalidation |
| Withdraw | in_review | withdrawn (new terminal state, subject to schema decision) | author only; reason; expected version |
| Approve for evaluation | in_review | approved_for_evaluation | authorized reviewer; exact current revision; current source; passing required gates if evaluation has already run, otherwise this is authorization to evaluate only |
| Reject | in_review / approved_for_evaluation | rejected | authorized reviewer; reason; expected version |
| Supersede | eligible prior Candidate | superseded | explicit successor linkage; owner/source scope; reason; expected version |
| Evaluate | approved_for_evaluation | evaluation result stored separately | isolated Sandbox; exact revision + fixture + evaluator + policy hashes; idempotency/fencing |
| Invalidate evaluation | any evaluated Candidate whose inputs drift | invalidated evaluation result | deterministic drift detection; append-only reason/evidence |

**Compatibility issue:** current create operation creates an `in_review` Candidate and a `submitted` Decision in one transaction. This is safe against implicit creation, but it does not implement a separately editable draft. P3.4.2 must either (a) introduce draft creation and an explicit submit command, or (b) formally remove draft from the lifecycle contract. Recommended: (a), while preserving old create endpoint behavior only as a versioned compatibility command or migrating the route to explicit draft semantics.

**Withdrawn state:** the current database check does not include `withdrawn`. Decide whether withdrawal should be represented as a new status or as an append-only `withdrawn` decision with the Candidate status moved to a terminal `rejected`-like state. Recommended: add `withdrawn` as a distinct status so author withdrawal is not misrepresented as reviewer rejection.

## 3. Mandatory invariants for P3.4

- Candidate and every revision remain inert declarative data. Tool codes are references, never grants.
- Candidate owner remains the originating human principal; organization admin does not bypass owner privacy.
- Every command rechecks organization, owner, source Agent scope, Experience status/version/content hash, occurrence-set hash, Evidence integrity, Assessment hash/integrity, and the explicitly approved Candidate Policy version.
- Any source or policy drift blocks submit, evaluation and approval. It never silently detaches provenance.
- Revision content and decision history are append-only. Every mutation creates a new revision or decision; no historical proposal JSON is overwritten.
- Every state mutation requires expected version/revision and an idempotency key where retryable.
- Stale writes return conflict and produce no success audit event.
- Evaluation runs outside database row-lock transactions; completion is fenced by run ID, lease generation and exact Candidate revision hash.
- Evaluation outcome is not human approval. Human approval is not Skill Release authorization.
- No P3.4 action may mutate AgentCapability, Tool grants, Agent configuration, Runtime discovery or installation.

## 4. P3.4 execution slices

### P3.4.1 Baseline reconciliation
- [x] Inventory models, migrations, policy registry, create service, read routes and Workbench.
- [x] Record lifecycle mismatch and missing command/read surfaces.
- [x] Define proposed transition contract and invariants.
- [x] Confirm all seven product choices below with the user on 2026-12-07.

### P3.4.2 Candidate authoring and versioning
- [x] Separate draft creation from submission (implemented on stacked PR #53; CI pending for latest head).
- [x] Add edit-as-new-revision, submit, withdraw, supersede and reject commands (implemented on stacked PR #53; CI pending).
- [x] Add revision history and source provenance read models (implemented on stacked PR #53; CI pending).
- [x] Add expected-version and idempotency protections to lifecycle commands (implemented on stacked PR #53; CI pending).
- [x] Revalidate provenance and policy before submit/review approval (implemented on stacked PR #53; CI pending).

### P3.4.3 Evaluation
- [ ] Candidate Evaluation aggregate and immutable evaluation runs.
- [ ] Versioned evaluation suite and synthetic fixture registry.
- [ ] Isolated Sandbox execution with deny-by-default tools and side effects disabled.
- [ ] Persist fixture, evaluator, Sandbox policy, Tool fixture and Candidate revision hashes.
- [ ] Correctness, schema, safety, stop/escalation, failure-mode and regression assertions.
- [ ] passed / failed / inconclusive / invalidated outcomes with immutable evidence.
- [ ] Worker crash, retry, lease fencing and idempotency tests.

### P3.4.4 Human review
- [ ] Review queue, Candidate detail, revision diff, source provenance and evaluation report.
- [ ] Authorized reviewer, reasoned decisions, expected revision and append-only decision history.
- [ ] Decide whether author/reviewer separation applies to every Candidate or only high-risk classes.
- [ ] Approval requires a passing evaluation for the exact current revision.
- [ ] Prove approval has no Release, installation, capability or Tool permission side effect.

## 5. Confirmed product decisions (2026-12-07)

The user confirmed all seven recommended governance rules as the P3.4 implementation baseline:

1. **Author/reviewer separation:** distinct humans for all Candidate approvals.
2. **Visibility:** private to the originating human by default; only a named reviewer with explicit, auditable owner-issued delegation can read/review. Organization admin alone does not grant visibility.
3. **Draft lifecycle:** create as `draft`; explicit submit moves it to `in_review`.
4. **Withdrawal:** distinct terminal `withdrawn` state and append-only decision event.
5. **Evaluation fixtures:** synthetic fixtures only in v1; no live customer connectors or production credentials.
6. **Thresholds:** no hard-coded score/recurrence thresholds; use explicitly approved, versioned organization policy.
7. **Approval meaning:** `approved_for_evaluation` authorizes isolated evaluation only. It does not publish/install a Skill or grant Tools. Any later Skill Release requires a separate governance phase.

## 6. Dependency and rollout gate

P3.4 baseline work can proceed independently, but end-to-end Candidate source-integrity acceptance depends on P3.3 Evidence verification and invalidation closure. The implementation PRs must not claim the full P3.4 exit criteria until the P3.3 prerequisite is merged and its PostgreSQL/Runtime checks are green.

Before implementation:
- Recheck PR #48 disposition and PostgreSQL CI; do not infer merge from individual green checks when aggregate status is pending.
- Recheck P3.3 PR #50 and #51 merge state and exact base/head SHAs.
- Rebase the P3.4 implementation branch onto the resulting main after P3.3 changes land.
