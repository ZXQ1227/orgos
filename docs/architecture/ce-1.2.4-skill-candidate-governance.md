# CE-1.2.4 Skill Candidate Governance

## Status

CE-1.2.4.1 Candidate/Revision/Decision persistence, bounded inert Proposal contract, canonical proposal hashing, and the pure Eligibility Policy evaluator are present on the CE-1 base branch. The CE-2.1 policy-registry implementation branch adds organization-scoped policy persistence and governance commands in migration 0033.

The policy evaluator is separate from Experience Assessment scoring. It requires an explicitly approved organization-scoped policy, a different human approver from the policy author, a supported scoring-policy version, a verified deterministic Assessment, an accepted and current Experience snapshot, matching content/occurrence hashes, owner identity match, and explicit recurrence/quality thresholds supplied by the approved policy. It returns stable rejection reason codes and has no persistence or capability-grant side effects.

No Candidate Policy is seeded or implicitly approved. A missing policy returns `candidate_policy_unconfigured`; draft/disabled policies are rejected. Migration 0033 adds immutable organization/version-scoped policy definitions, approval/disable decisions, database transition guards, and append-only decision updates. The service layer creates draft versions, requires a different human to approve, permits explicit disable with a reason, and resolves only an explicitly named approved version. There is no implicit default policy.

The CE-2.1 branch exposes organization-scoped Policy administration routes for draft creation, policy listing/detail, distinct-human approval, reasoned disable, and immutable decision-history reads. Mutating Policy routes require `experience.policy.manage` in addition to central token, revocation, and organization-scope checks. The CE-2.2 slice now adds an explicit human Candidate creation endpoint, a dedicated `experience.candidate.create` permission, durable organization-scoped idempotency keys, and a single transaction that locks the accepted Experience, explicitly named approved Policy, and exact Assessment before re-verifying the bounded occurrence/evidence snapshot. Candidate, immutable proposal revision, submitted decision, and audit event are committed together. Existing source/assessment hashes and policy version are captured; a disabled or missing policy, stale assessment, owner mismatch, or unverified evidence fails closed. Candidate creation does not grant capabilities or publish Skills. Review, evaluation, and release governance remain pending. The newest Candidate-creation CI run is queued/in progress; no full workflow pass is claimed yet.

## 1. Purpose and non-goals

CE-1.2.4 defines the controlled transition from reviewed Experience evidence to a proposed reusable Skill. It must not turn a high assessment score into executable capability.

The workflow has four distinct artifacts:

1. **Experience**: an owner-scoped, reviewable pattern with immutable Run Occurrences and source evidence.
2. **Assessment**: an immutable, versioned quality/integrity result bound to exact Experience content and occurrence-set hashes.
3. **Skill Candidate**: a human-authorized proposal derived from an accepted Experience and one exact Assessment snapshot. It is not executable.
4. **Skill Release**: a separately evaluated, approved, versioned artifact that may be made available to explicitly authorized Agents through a later runtime-governance workflow.

This phase does not implement automatic prompt-to-skill generation, automatic installation, automatic Agent permission changes, shared organization memory, or silent mutation of existing Skills.

## 2. Normative invariants

- Assessment is necessary evidence, never authorization.
- Candidate creation requires a human action. No extractor, assessment worker, Agent, or scheduled job may create or approve a Candidate implicitly.
- Candidate source binding is immutable: organization, owner identity, source Agent, Experience ID/version/content hash, Assessment ID/hash, scoring policy version, and occurrence-set hash are captured at creation.
- Candidate creation is rejected if the Experience is not currently `accepted`, if its content/version changed, if the Assessment is stale, or if integrity is not `verified`.
- Recurrence and score thresholds are policy inputs, not hard-coded assumptions. Until a labeled evaluation corpus and policy approval exist, the system must not claim a calibrated threshold or auto-pass a Candidate.
- Candidate content is a proposal, not trusted executable code. Any generated instructions, tool references, schemas, or examples remain inert data.
- A Candidate cannot grant a capability, add an AgentCapability, modify Tool Grants, bypass approval, or change Agent configuration.
- Review decisions are attributable, reasoned, version-checked, and audited.
- Rejection does not delete source Experience, Assessment, Occurrences, or Evidence.
- Candidate and Release history is append-only at the decision/version level. Corrections create a new revision or superseding record rather than rewriting the historical decision.
- All reads and writes preserve the existing organization, human owner, and source Agent boundaries. Organization admin does not gain access to another person's private Experience or Candidate by virtue of the admin role alone.

## 3. Candidate creation gate

The create operation must evaluate all gates in one transaction against freshly locked rows:

1. The caller is the active original human owner of the Experience and is in the source Agent scope.
2. The Experience is `accepted`; rejected, archived, or pending-review records are ineligible.
3. The submitted Assessment ID belongs to this Experience and organization.
4. Assessment Experience version and content hash exactly match the locked current Experience.
5. Assessment occurrence-set hash still matches the current bounded occurrence set.
6. Assessment integrity is `verified`; `missing` or `failed` integrity is not eligible.
7. Assessment schema and scoring policy versions are supported and explicitly enabled by organization/system policy.
8. The policy's recurrence and quality conditions pass. Policy must be versioned and explainable. If no approved threshold policy is configured, creation fails closed with a stable `candidate_policy_unconfigured` result.
9. The human explicitly confirms creation and supplies a concise purpose / intended outcome.

Do not infer candidate eligibility from the numeric score alone. A high score cannot offset evidence integrity failure, contradiction, stale content, or missing policy configuration.

## 4. Candidate lifecycle

Proposed states:

- `draft`: immutable candidate proposal created; not available to Agents.
- `in_review`: submitted for a distinct reviewer decision.
- `approved_for_evaluation`: human reviewer authorizes sandbox evaluation only.
- `rejected`: terminal for this candidate revision; requires a reason.
- `superseded`: a newer candidate revision explicitly replaces this one.

Evaluation outcome is stored separately from review status:

- `not_run`
- `passed`
- `failed`
- `inconclusive`
- `revoked`

Approval for evaluation is not approval for publication. A failed or inconclusive evaluation cannot be promoted. Reopening a rejected Candidate requires a new revision with explicit lineage and a new review decision.

## 5. Candidate payload contract

The candidate proposal should be structured and bounded, with no executable interpretation at ingestion:

- stable candidate ID and revision;
- display name and purpose;
- trigger / applicability conditions;
- required input schema and validation rules;
- ordered procedure expressed as declarative steps;
- allowed Tool codes (references only, never grants);
- expected output schema;
- failure modes, stop conditions, and human escalation conditions;
- provenance references to the source Experience and Assessment;
- known limitations and excluded scenarios;
- author, reviewer, timestamps, policy versions, and decision reason.

No raw Run transcript, provider messages, tool arguments/results, secrets, credentials, or copied Deliverable bodies may be included. Source evidence remains linked through the Experience/Occurrence evidence model. The candidate must carry source IDs and hashes, not duplicated source content.

## 6. Evaluation boundary

Evaluation runs only after a reviewer approves the Candidate for evaluation.

- Execute in an isolated, non-production sandbox with no inherited production credentials or grants.
- Use synthetic fixtures and a curated regression set. Real customer evidence is not copied into the sandbox by default.
- Tool access is allowlisted per evaluation run and side-effecting tools are disabled or replaced with deterministic fixtures.
- Capture input fixture IDs/hashes, Candidate revision hash, evaluator version, sandbox policy version, tool fixture versions, outputs, assertions, resource limits, and terminal result.
- Evaluate correctness, schema conformance, safety boundaries, deterministic replay where applicable, failure handling, and regression against previously passing fixtures.
- A passing evaluation is scoped to the exact Candidate revision and evaluation suite version. Any candidate content, tool reference, schema, evaluator, or relevant policy change invalidates that pass and requires a new evaluation.
- Evaluation results are evidence, not runtime grants.

## 7. Release and promotion boundary

A later phase may define Skill Release and installation, but CE-1.2.4 must preserve these requirements:

1. A distinct release artifact has immutable version and content hash.
2. Publication requires a separate authorized human decision after a passing evaluation.
3. Installation is explicit per Agent and organization, with capability/grant checks and audit events.
4. Installation cannot silently broaden Tool Registry permissions or bypass per-call approval.
5. Rollback disables the affected release for future dispatch while preserving run history and audit evidence.
6. Existing in-flight Runs retain their original release/version snapshot and cannot silently switch behavior mid-execution.
7. Revocation and uninstall are propagated through the same identity and runtime governance controls used elsewhere in OrgOS.

No CE-1.2.4 endpoint may write to `agent_capabilities`, Tool Grants, or Agent configuration.

## 8. Proposed persistence boundaries

Implementation should prefer separate records over overloading `Experience` or `AgentCapability`:

- `SkillCandidate`: immutable source binding, owner/Agent scope, current revision pointer, lifecycle state, purpose, proposal payload, canonical hash.
- `SkillCandidateRevision`: immutable structured proposal, revision number, schema version, content hash, creator and creation time.
- `SkillCandidateDecision`: append-only submit/review/approve/reject/supersede decisions, actor identity, reason, expected revision, timestamp.
- `SkillEvaluationRun`: candidate revision hash, suite/evaluator/sandbox policy versions, execution identity, outcome, bounded result summary, evidence hashes.
- `SkillRelease` and installation records: explicitly deferred to the later publication phase.

Use composite organization foreign keys wherever parent/child tenant consistency is required. Add database constraints for valid state values, positive revisions, hash shape, and idempotency. Do not rely on application-only checks for cross-organization links. Candidate source identity must be derived from the persisted Experience and verified actor context, never accepted as arbitrary client input.

## 9. API and authorization outline

Proposed routes, subject to API review:

- `POST /organizations/{org}/experiences/{experience}/candidates`: implemented owner-only creation from a specific assessment and explicitly approved Candidate Policy; requires a human proposal and idempotency key.
- `GET /organizations/{org}/skill-candidates`: owner/source-Agent scoped list.
- `GET /organizations/{org}/skill-candidates/{candidate}`: owner/source-Agent scoped detail and decision history.
- `POST /organizations/{org}/skill-candidates/{candidate}/submit`: author submits an immutable revision for review.
- `POST /organizations/{org}/skill-candidates/{candidate}/decisions`: authorized reviewer approves evaluation or rejects with reason; author/reviewer separation policy must be explicit.
- `POST /organizations/{org}/skill-candidates/{candidate}/evaluations`: only approved candidate revisions may start a sandbox evaluation; the caller cannot supply a trusted pass/fail result.
- `GET /organizations/{org}/skill-candidates/{candidate}/evaluations`: owner/reviewer-scoped evaluation history.

Every route must use existing organization authorization plus explicit owner/source-Agent checks. Cross-tenant and out-of-scope object IDs return 404 where appropriate. Human-only actions reject service principals and Agent actors. Permission mapping must be explicit and covered by route-level regression tests.

## 10. Transaction, concurrency, and idempotency

- Candidate creation locks Experience, then locks/reads the exact Assessment and current Occurrence set in a consistent order.
- Compare version/content/occurrence-set hashes after locks are acquired.
- A unique constraint prevents duplicate active candidate creation for the same Experience version + Assessment hash + candidate policy version unless an explicit new revision is requested.
- Review decisions use optimistic revision checks and an append-only decision record.
- Evaluation start uses an idempotency key and immutable candidate revision hash.
- Evaluation completion is fenced by evaluation-run ID, lease generation, and candidate revision hash. A stale worker cannot publish a result for a newer revision.
- A candidate revision changing during evaluation invalidates the run for promotion, even if the worker later reports success.
- Database transaction boundaries must not hold candidate row locks while executing long-running sandbox work.

## 11. Observability and audit events

Record structured, non-sensitive events for candidate creation, submission, review approval/rejection, evaluation start/completion/failure, supersession, and revocation. Include organization, actor, Candidate/revision IDs, source Experience/Assessment IDs and hashes, policy/evaluator/sandbox versions, idempotency key hash, and decision reason code. Do not put proposal bodies, raw evidence, prompts, tool payloads, or secrets in generic audit metadata.

## 12. Rollout sequence and acceptance gates

**CE-1.2.4.1 Schema and provenance**

- [x] Add candidate/revision/decision ORM schema, read models, and migration 0031.
- [x] Enforce composite tenant and exact source Experience/Assessment snapshot constraints.
- [x] Add database-enforced immutable source binding plus immutable revision/decision updates.
- [x] Add model/schema regression tests for provenance and actor constraints.
- [ ] Execute PostgreSQL cross-tenant FK, source-binding immutability, revision/decision immutability, duplicate creation, and downgrade/re-upgrade tests in CI.
- [x] Add deterministic canonical proposal JSON and SHA-256 helpers with key-order, ordered-step, non-object, and non-finite-value tests.
- [x] Verify the canonical proposal hash in the read schema so mismatched persisted content is rejected at the API serialization boundary.
- [ ] Enforce canonical proposal hash at revision creation/persistence in the service layer.

**CE-1.2.4.2 Owner-scoped API and human review**

- Implement creation gate and owner-scoped read APIs.
- Implement submit/review transitions with actor separation, optimistic locking, reason requirements, and audit events.
- Prove no Agent/Service Principal can create or approve a Candidate.
- Prove no route writes AgentCapability, Tool Grants, or Agent configuration.

**CE-1.2.4.3 Isolated evaluation runtime**

- Implement sandbox evaluation with deny-by-default tool policy, no production secrets, fixture-only I/O, bounded resources, and immutable run snapshots.
- Add crash/retry/fencing and idempotency tests.
- Bind every result to exact Candidate revision, evaluator, suite, and sandbox policy hashes.

**CE-1.2.4.4 Release authorization (separate phase)**

- Define Skill Release, publication approvals, explicit per-Agent installation, grant checks, revocation, and rollback.
- Preserve in-flight Run version snapshots.
- Keep publication and installation disabled until security review and end-to-end tests pass.

## 13. Explicit unresolved decisions

These decisions must be settled before implementation; do not silently choose defaults:

- Whether author and reviewer must be different humans for every Candidate or only for higher-risk skill classes.
- Whether candidate visibility is private to the original owner or may be shared with a named reviewer under explicit delegation.
- Which recurrence/quality policy versions are enabled and their thresholds; must be calibrated on a labeled corpus.
- Which skill payload schema and supported declarative step types are permitted in v1.
- Whether evaluation can use a controlled read-only connector subset or must be fixture-only for all v1 cases.
- Which human permission grants the right to approve evaluation and later publish a release.
