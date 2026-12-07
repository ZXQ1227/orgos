# P3.3–P3.7 Capability Evolution: Execution Plan & Product Requirements

- Status: Planning baseline; no feature implementation is included in this document-only slice.
- Planning base: `main` at `aadd07f718e46477ffc0f2ebee0599aadd03e399` (2026-12-07).
- Scope: close P3.3 Memory; complete P3.4 Skill Candidate governance; deliver P3.5 Skill Release; deliver P3.6 controlled capability sharing; deliver P3.7 outcome feedback and quality evolution.
- Governing product principle: **evidence before capability, explicit approval before distribution, explicit assignment before runtime use**.

## 1. Executive outcome

Build one end-to-end, auditable capability lifecycle:

`AgentRun → Experience → verified Evidence → Memory / Assessment → Skill Candidate → isolated Evaluation → human approval → immutable Skill Release → explicit Agent installation → pinned Runtime use → outcome feedback → quality reassessment`

Memory and Skill are different asset types:

- **Memory** is authorized context for a particular user, Agent, organization grant, or task session. It helps an Agent understand context. It is not proof of competence.
- **Experience** is a reviewed learning record derived from real execution and reference-only evidence.
- **Skill Candidate** is a non-executable proposal for a reusable procedure.
- **Skill Release** is an immutable, versioned procedure package that can be assigned to Agents.
- **AgentCapability** is a proficiency/fit record. It is not a Skill package, installation record, Tool grant, or execution permission.

P3 is complete only when a real Run can be traced through these boundaries and a subsequent outcome can be attributed to the exact Skill and Memory versions used.

## 2. Repository baseline and existing implementation

Verified against the repository on 2026-12-07:

| Area | Existing baseline | Planning consequence |
|---|---|---|
| Experience | CE-1 extraction, owner-scoped lifecycle, reference-only evidence, immutable deterministic assessment and source snapshots | Reuse; do not rebuild extraction or assessment |
| Experience ownership | Explicit human ↔ `user_agent` binding and owner-model migration exist | Preserve original signed human provenance; do not silently transfer old records |
| Candidate persistence | Candidate, immutable revision, decision and source/assessment snapshot records exist (migrations 0031–0032) | Extend existing aggregate; do not create a parallel Candidate table |
| Candidate policy | Versioned organization policy registry, separate-human policy approval/disable and explicit policy selection exist | Reuse policy registry; no default or implicit policy |
| Candidate creation | Human-triggered, idempotent, transaction-locked creation from accepted Experience + exact Assessment + approved policy exists | Complete review, revision, evaluation and approval workflows around it |
| Capability Workbench | `/capabilities` and Experience/Candidate read surfaces exist | Extend the existing Workbench, not a second console |
| Memory | P3.3 schema, owner binding, four scopes, evidence refs, grants, lifecycle API and Runtime context retrieval exist on main | Close integrity, deletion/invalidation, fail-closed and management UX gaps |
| Skill Release | No complete immutable package registry, Agent installation, discovery, upgrade or revoke path is present in the inspected tree | New P3.5 capability, integrated with current Runtime/Sandbox contracts |
| Feedback loop | No end-to-end version-attributed Skill outcome and quality loop is present | P3.7 must add execution attribution and durable evaluation snapshots |

### 2.1 Current in-flight work

- `main` is at `aadd07f`.
- PR #48 `workbench/p3-4-memory-evidence-revalidation` is open as Draft. It adds a PostgreSQL test proving that a changed AgentRun action hash blocks Runtime Memory context with HTTP 409 and emits no `memory.context_retrieved` audit event. It is test-only; it does not yet close deletion, unsupported evidence type, or Memory UI work.
- PR #48's head status is pending in the observed repository snapshot. Do not treat it as merged or CI-green. Revalidate it before stacking implementation work.
- Main's check-runs observed during this planning pass were cancelled, so this plan does not claim that the current head has a clean green CI run.

## 3. Confirmed architecture decisions (normative)

These decisions are carried forward and are not reopened by the implementation slices unless a new ADR explicitly supersedes them.

1. Capability ownership is **hybrid**: Agent-private and organization-shared assets are supported.
2. Governance is **individual**: every promotion, sharing and approval decision has an accountable human/owner.
3. Experience default owner is `user_agent`; the original human issuer/subject remains immutable creator/consent provenance.
4. Evidence retention is **reference-only**: source type, source ID, source hash and bounded metadata only. Never copy raw prompts, provider messages, Tool inputs/outputs, secrets, credentials or full Deliverable bodies into Memory, Experience or Candidate.
5. Memory scopes are exactly `agent_private`, `user_private`, `org_shared`, and `task_session`.
6. Memory authorization is applied before ranking. Similarity scores never establish access.
7. Memory grants, Skill publication, Skill installation and capability sharing never grant Tool permissions, Runtime authority, budget, approvals or access to unrelated data.
8. Candidate content is inert declarative data. Candidate approval is not release; release is not installation; installation is not a Tool grant.
9. Skill Releases are immutable. Corrections create a new version. Every Run pins the exact Skill Release version it started with.
10. No Agent may approve its own promotion, widen its own sharing scope, install an unassigned Skill, or bypass a human approval gate.
11. All mutations are organization-scoped, owner-authorized, version-checked, idempotent where retryable, and audited atomically with the state change.
12. Cross-organization and unauthorized private-resource lookups must not reveal resource existence.

## 4. Domain model and lifecycle contracts

### 4.1 Memory

Memory types remain bounded semantic data: facts, preferences, constraints, tags, and supported memory type labels. Memory must not become a transcript archive or a second Knowledge Base.

Lifecycle target:

`active → archived | revoked | expired | deleted → purged`

- `archived`: intentionally hidden from default retrieval but retained for owner history.
- `revoked`: explicitly invalidated; never retrieved or reactivated in place.
- `expired`: expiry reached; never retrieved.
- `deleted`: owner-requested logical deletion/tombstone; content and evidence are immediately unavailable to all retrieval and UI read paths.
- `purged`: payload, evidence refs and grants physically removed according to retention policy; retain only the minimum non-content audit/tombstone metadata required for accountability and legal retention.

Deletion must be idempotent, version-checked and audited. Deleting a Memory must revoke all associated grants in the same transaction. Source deletion, source revocation, source scope change or source hash mismatch invalidates the dependent Evidence; a Memory with invalid required evidence must be excluded from Runtime context. Do not silently detach invalid Evidence and continue using the Memory.

Evidence verification result contract:

- `verified`: source exists, belongs to the expected organization and allowed source scope, is not revoked/deleted, and its canonical current hash equals the stored hash.
- `missing`: source cannot be resolved.
- `mismatch`: source exists but hash differs.
- `revoked`: source or delegation has been revoked.
- `out_of_scope`: source belongs to another organization/Agent/task boundary.
- `unsupported_type`: source type is not in the explicit resolver registry.
- `malformed_reference`: ID/hash/type is malformed or incomplete.
- `resolver_error`: resolver cannot establish integrity.

For Runtime context, only `verified` is eligible. All other outcomes fail closed. The Runtime must not partially include an invalid Memory, must not emit `memory.context_retrieved` for it, and must emit a safe rejection/integrity audit record without copying sensitive source content. An unexpected exception is `resolver_error`, never an implicit pass.

Required Memory management UI:

- Scope-aware list with filters for status, type, owner Agent, expiry and evidence integrity.
- Detail view showing bounded content, owner/scope, version/hash, timestamps, expiry, source references and verification state.
- Actions: archive, revoke, delete; grant/revoke access only where the current actor is authorized.
- Every destructive action requires a reason and current expected version; deletion has a clear irreversible/purge warning.
- Show stale-version conflicts, permission errors, evidence invalidation and resolver outages distinctly.
- Organization switching clears all stale rows and selected detail state.
- No UI affordance may imply that a Memory grant enables Tool access or execution.

### 4.2 Skill Candidate

Candidate is a governed proposal, not a runnable artifact.

Target lifecycle:

`draft → in_review → approved_for_evaluation → evaluated → approved | rejected | superseded`

Evaluation result is a separate immutable dimension:

`not_run | passed | failed | inconclusive | invalidated`

Candidate revision contract:

- Every revision is a complete immutable proposal snapshot with schema version, canonical content hash and creator identity.
- A revision binds exact source Experience IDs/versions/content hashes, Assessment IDs/hashes, occurrence-set hashes, scoring-policy versions and Candidate policy version.
- Any change to proposal content, source set, source status, source hash, evaluator, fixture suite or relevant policy invalidates previous evaluation evidence.
- A new revision never overwrites the previous revision or its decisions.
- Candidate source provenance remains append-only per revision.
- Tool codes are references only. No Tool permission or executable code is accepted in Candidate content.

Candidate creation and transition gates:

1. Only a verified human can explicitly create/submit a Candidate.
2. All source Experiences must be accepted, current, same organization, same accountable owner and authorized Agent scope.
3. The exact Assessment must belong to each source Experience and match its current version/content/occurrence snapshot.
4. Evidence integrity must be verified; missing, mismatched, revoked, unsupported or stale sources block creation and every later promotion.
5. An explicitly named approved Candidate policy is required. No implicit default policy or uncalibrated hard-coded score threshold.
6. Mutations require `expected_revision` / `expected_version`; stale writes return 409 and create no success audit event.
7. Evaluation can start only after explicit human authorization for evaluation.
8. Final approval requires a passing evaluation for the exact revision and an authorized human decision. For organization-shared promotion, the final approver must be distinct from the Candidate creator/owner.
9. Rejection requires a reason. Reopening requires a new revision with explicit lineage.
10. Candidate approval does not create an AgentCapability, publish a Skill, install a Skill or modify Agent configuration.

Evaluation requirements:

- Run only in isolated Sandbox, never in production Agent Runtime.
- Use synthetic fixtures and curated regression cases by default; do not copy private/customer source payloads into evaluation.
- Side-effecting Tools are disabled or replaced with deterministic fixtures. Any permitted evaluation Tool access is explicit, scoped and temporary.
- Persist Candidate revision hash, fixture/suite version, evaluator version, sandbox policy version, Tool fixture versions, input/output hashes, assertions, resource limits, safety findings and terminal result.
- Evaluate functional correctness, input/output schema conformance, safety boundaries, failure/stop behavior, regression and replayability.
- A pass applies only to the exact evaluated revision and exact evaluator/suite/policy snapshot.

### 4.3 Skill Release

A Skill Release is an immutable, versioned, installable package created only from an approved Candidate revision with a passing evaluation.

Portable package baseline:

- `SKILL.md` with canonical frontmatter: name, description, version, skill ID, release ID, compatibility, trigger, prerequisites, steps, failure modes, expected outputs and provenance.
- Optional `references/` for bounded static documentation.
- Optional `scripts/` only when explicitly declared, statically inspected, signed/hashed and executed through the existing Sandbox boundary.
- No embedded credentials, secrets, arbitrary network access, hidden Tool grants or unreviewed dynamic code.
- A canonical manifest includes package schema version, content hash, source Candidate/revision hash, evaluation IDs/hashes, publisher/approver identities, compatibility constraints and creation time.

Release lifecycle:

`prepared → published → deprecated | revoked`

- `prepared` is private to the release workflow and cannot be discovered by Agents.
- `published` is immutable and eligible for explicit installation only.
- `deprecated` prevents new installations by default; existing installations remain pinned until an explicit upgrade/rollback decision.
- `revoked` immediately blocks new discovery and future dispatch. In-flight Runs retain their original snapshot and follow the existing Runtime cancellation/revocation policy; never silently swap code mid-Run.
- A rollback is an explicit reassignment to a prior still-valid Release, not mutation of the revoked Release.

Installation lifecycle:

`not_installed → installed(version pinned) → upgrade_pending → installed(new version) | uninstalled`

- Install, upgrade, uninstall and rollback are explicit Agent-scoped control-plane operations.
- Every install references exact `agent_id + skill_id + release_id + version + content_hash`.
- Runtime discovery returns only published, non-revoked releases explicitly assigned to that Agent and compatible with the current Runtime.
- Run creation snapshots the exact installed Release IDs, versions and hashes. A running task never resolves a moving `latest` pointer.
- Uninstall prevents future discovery/dispatch; it does not rewrite historical Runs.
- Skill instructions cannot self-authorize Tools. Tool Registry grants, approvals and per-call policies remain independent.

### 4.4 Capability sharing and Agent capability state

Keep these concepts separate:

- Skill Release: immutable procedure artifact.
- Skill assignment: which Agent is allowed to discover/use an exact Release.
- Capability ownership/share grant: who owns the capability and which Agents/principals may use it.
- AgentCapability: measured proficiency/fit for a capability, with evidence and assessment version.
- Role capability requirement: what a Role needs; a requirement is not an Agent grant.

Sharing rules:

1. Private is the default.
2. Sharing to another Agent or organization requires an explicit owner decision, target scope, purpose, expiry (where appropriate) and audit event.
3. Organization sharing never means every Agent automatically receives the Skill.
4. A shared capability does not automatically install a Skill; assignment remains a separate decision.
5. No sharing action changes Tool grants, budgets, Runtime permissions or approval policy.
6. The owner can revoke a share. Revocation blocks future discovery/use and is checked at dispatch, not only at install time.
7. Agent proficiency is evidence-backed and advisory. Role matching may use it as a signal but cannot treat it as a security permission.
8. Capability ownership remains hybrid; governance remains individual. Shared assets retain a named accountable owner.

### 4.5 Outcome feedback and quality

Every Skill-backed Run must record:

- exact Skill Release IDs, versions and content hashes;
- exact Memory IDs, versions and content hashes actually retrieved;
- Candidate/Experience provenance chain where available;
- Runtime, Sandbox, evaluator and policy versions;
- task/run IDs and correlation IDs;
- terminal outcome, acceptance criteria results, safety findings, intervention and retry metadata.

Feedback categories:

- `success`: acceptance criteria verified;
- `partial`: some criteria met, explicit gap recorded;
- `failure`: criteria not met or execution terminally failed;
- `unknown`: insufficient evidence; never counted as success.

Quality dimensions:

- task outcome / acceptance rate;
- schema and artifact correctness;
- safety and policy compliance;
- reliability across retries and failure modes;
- intervention / escalation rate;
- latency and resource cost;
- regression against the pinned evaluation suite;
- evidence freshness and provenance integrity.

Quality rules:

- One successful Run never promotes a Candidate or increases proficiency by itself.
- Unknown outcomes are excluded from success-rate denominators and remain visible.
- Evaluation snapshots are immutable and version-bound.
- Quality thresholds are explicit, versioned policy inputs. Do not invent calibrated thresholds before a labeled baseline exists.
- Degradation creates an alert/reassessment recommendation. Automatic quarantine is permitted only for deterministic integrity/security violations under a documented policy; ordinary quality rollback requires an authorized human decision.
- Revocation is immediate for confirmed integrity compromise, malicious content or permission-boundary violation, with an auditable emergency reason.
- Feedback must not copy raw user/customer content into the capability record.

## 5. Detailed execution backlog

### P3.3 — Memory integrity, deletion and management UI

**P3.3.1 Evidence verification contract**
- [ ] Define a typed Evidence resolver registry for every supported source type.
- [ ] Verify source existence, organization, Agent/Run scope, source status, delegation/revocation and canonical hash.
- [ ] Return stable integrity states and reason codes; never leak source payloads.
- [ ] Add PostgreSQL tests for valid source, changed hash, deleted source, revoked source, wrong organization, wrong Agent, unsupported type, malformed ID/hash and resolver exception.
- [ ] Confirm transaction/isolation behavior when source mutation races with Memory retrieval.

**P3.3.2 Runtime fail-closed boundary**
- [ ] Validate every Evidence ref before a Memory enters the context buffer.
- [ ] Reject the whole Memory if any required Evidence is invalid; do not partially serialize it.
- [ ] Ensure authorization is applied before ranking and rechecked at the retrieval boundary.
- [ ] Emit `memory.context_retrieved` only after all checks pass and the item is actually included.
- [ ] Emit safe integrity-rejection audit metadata for rejected items; no success audit on rejected items.
- [ ] Map stale/invalid integrity to stable 409/422 domain errors; unexpected resolver exceptions fail closed.
- [ ] Test no invalid Memory appears in prompt/context, no retrieval success event is emitted, and no cross-tenant existence leaks.

**P3.3.3 Deletion, invalidation and retention**
- [ ] Add explicit logical delete state/metadata and owner-authorized delete API.
- [ ] Make delete idempotent and require expected version + reason.
- [ ] Revoke all grants and remove the Memory from retrieval immediately in the same transaction.
- [ ] Define dependent Memory behavior when an Evidence source is deleted/revoked/changed; default is invalidate, never silently detach.
- [ ] Add retention/purge worker or bounded maintenance command; physical purge removes content/evidence/grants while preserving only approved non-content audit metadata.
- [ ] Define behavior for task-session expiry and user-agent binding revocation.
- [ ] Add audit events for deleted, invalidated, purged and failed purge attempts.

**P3.3.4 Memory API and Workbench UI**
- [ ] Add owner-scoped paginated list/detail endpoints and server-side filters.
- [ ] Add integrity state and safe reason code to read models.
- [ ] Add Memory tab to the existing `/capabilities` Workbench or a clearly linked Memory sub-route.
- [ ] Implement list, filters, detail, evidence provenance, expiry and scope labels.
- [ ] Implement archive/revoke/delete and grant/revoke flows with expected version and reason.
- [ ] Implement loading, empty, permission-denied, conflict, resolver-error and organization-switch states.
- [ ] Add browser acceptance for all Memory actions and confirm no stale organization data remains visible.

**P3.3 exit criteria**
- All supported Evidence types have explicit resolvers and unsupported types fail closed.
- Invalid, missing, revoked or mismatched Evidence can never enter Runtime context.
- Delete/revoke/expiry immediately removes Memory from retrieval; purge is tested and auditable.
- PostgreSQL isolation/concurrency, migration round-trip, API auth, Runtime E2E and browser UI tests pass.
- No Tool permission, Agent capability or Runtime authority is created by Memory operations.

### P3.4 — Skill Candidate governance completion

**P3.4.1 Baseline reconciliation**
- [ ] Revalidate PR #48 and merge only after PostgreSQL CI and security review pass.
- [ ] Inventory current Candidate models, revision constraints, policy registry, idempotent create route, list/detail read routes and current Workbench behavior.
- [ ] Publish a transition matrix and align database constraints, service commands and UI labels.
- [ ] Add explicit Candidate detail/revision history and source provenance view.

**P3.4.2 Candidate authoring and versioning**
- [ ] Complete create, edit-as-new-revision, submit, withdraw, supersede and reject commands.
- [ ] Validate bounded declarative payload schema and canonical hash at every write/read boundary.
- [ ] Revalidate all linked Experience/Assessment/Evidence snapshots before each promotion.
- [ ] Require expected revision/version and idempotency keys for retryable commands.
- [ ] Preserve every revision and decision; never update historical proposal JSON in place.

**P3.4.3 Evaluation**
- [ ] Define Candidate Evaluation aggregate, immutable evaluation runs and evaluation suite registry.
- [ ] Build isolated Sandbox execution path with synthetic fixtures and disabled side effects by default.
- [ ] Persist fixture, evaluator, Sandbox policy, Tool fixture and Candidate revision hashes.
- [ ] Implement correctness, schema, safety, stop/escalation, failure-mode and regression assertions.
- [ ] Support passed/failed/inconclusive/invalidated with reason codes and immutable evidence.
- [ ] Re-run evaluation automatically only when explicitly requested or policy-approved; never silently reuse stale results.

**P3.4.4 Human review and approval**
- [ ] Add review queue, Candidate detail, revision diff, source evidence, evaluation report and decision history.
- [ ] Require reason for rejection and approval decision metadata.
- [ ] Enforce authorized reviewer and distinct-person rule for organization-shared promotion.
- [ ] Approval requires a passing evaluation of the exact current revision.
- [ ] Ensure Candidate approval has no Release, installation, capability or Tool permission side effect.

**P3.4 exit criteria**
- Candidate revision and decision history are immutable and concurrency-safe.
- Source/evaluation/policy drift invalidates prior eligibility and evaluation.
- Sandbox evaluation is isolated, reproducible and fully version-bound.
- Human approval is separate from evaluation and is audited.
- UI supports the complete create → revise → submit → evaluate → approve/reject path.

### P3.5 — Skill Release and Runtime integration

**P3.5.1 Package and registry**
- [x] Define Skill package manifest schema, canonical hashing, package validation and compatibility rules.
- [x] Add immutable Skill, SkillRelease and release provenance records.
- [x] Add deterministic package builder from an approved Candidate revision.
- [x] Validate `SKILL.md` frontmatter, references, optional scripts, package size and forbidden content.
- [x] Sign or attest the exact package hash; store immutable package bytes in the selected artifact storage boundary.
- [x] Add release history and integrity verification.

**P3.5.2 Release governance**
- [ ] Implement prepare, publish, deprecate and revoke commands.
- [ ] Require a distinct authorized human release decision after Candidate approval and passing evaluation.
- [ ] Keep publication, Agent assignment and Tool grants as separate operations.
- [ ] Make release immutable; fixes create a new release version.
- [ ] Add emergency revoke and explicit rollback-to-prior-release workflow.

**P3.5.3 Agent installation and discovery**
- [ ] Add explicit Agent↔SkillRelease installation records with exact version/hash.
- [ ] Add install, upgrade, uninstall and rollback APIs with optimistic concurrency.
- [ ] Enforce owner/share grant, Agent scope, organization, compatibility and release status at installation and every discovery/dispatch.
- [ ] Expose only assigned, published, compatible and non-revoked releases to the Agent.
- [ ] Pin exact release versions/hashes into Run snapshots and recovery/replay metadata.
- [ ] Ensure a running Run cannot silently switch Skill versions.

**P3.5.4 Runtime execution**
- [ ] Add Skill discovery to the existing Agent context/capability assembly path.
- [ ] Treat Skill steps as untrusted instructions under the existing Runtime policy.
- [ ] Keep Tool Registry grants and per-call approvals independent.
- [ ] Execute optional scripts only through the existing Sandbox identity, policy, resource and revocation boundary.
- [ ] Add revoke/uninstall race tests, cross-organization isolation and deterministic replay tests.

**P3.5 exit criteria**
- A passing Candidate can be packaged into an immutable Release only after human release approval.
- An authorized Agent can install, discover and use the exact pinned Release.
- Upgrade, rollback, uninstall and revoke work and are auditable.
- No Skill can mint Tool grants or bypass Runtime/Sandbox governance.
- E2E test proves release A used by Run 1 remains pinned while Agent upgrades to release B for Run 2.

### P3.6 — Capability sharing and proficiency

**P3.6.1 Capability identity and ownership**
- [ ] Define stable Capability identity separately from Skill ID and AgentCapability.
- [ ] Model hybrid ownership: private owner and organization-shared owner references.
- [ ] Preserve accountable human owner and immutable provenance on every shared record.
- [ ] Define capability-to-SkillRelease and capability-to-RoleRequirement relations without conflating them.

**P3.6.2 Explicit sharing and assignment**
- [ ] Add share request/grant/revoke records with target Agent/principal/org scope, purpose, expiry, version and actor.
- [ ] Default all new capabilities to private.
- [ ] Require explicit human approval for organization sharing and explicit Agent assignment.
- [ ] Recheck share revocation at discovery and dispatch.
- [ ] Ensure sharing does not implicitly install Skill or modify Tool/Runtime permissions.

**P3.6.3 Proficiency and role fit**
- [ ] Define evidence-backed AgentCapability assessment snapshots and evaluator versions.
- [ ] Separate observed proficiency from declared/installed Skill availability.
- [ ] Feed measured outcomes into proficiency with minimum sample and confidence metadata.
- [ ] Use proficiency only as an advisory dispatch signal; authorization remains separate.
- [ ] Add owner-facing sharing and capability inventory UI.

**P3.6 exit criteria**
- Private-by-default sharing is explicit, revocable and audited.
- Agent assignment, Skill installation and Tool permission are separate relations.
- Proficiency is evidence-backed and cannot be self-asserted by an Agent.
- Role matching remains advisory and cannot bypass security or dispatch approval.

### P3.7 — Feedback, quality and continuous evolution

**P3.7.1 Execution attribution**
- [ ] Add immutable Run↔SkillRelease usage snapshots.
- [ ] Record exact Memory versions actually retrieved, not merely available.
- [ ] Link every feedback item to Run, task, Agent, Skill Release, Candidate lineage and evaluator/policy versions.
- [ ] Ensure recovery/replay retains original version attribution.

**P3.7.2 Outcome collection**
- [ ] Add human-verified outcome feedback with success/partial/failure/unknown.
- [ ] Capture acceptance criteria, artifact checks, intervention, retry, escalation, safety and cost/latency metadata.
- [ ] Make duplicate feedback idempotent and corrections append-only.
- [ ] Keep raw task/customer content out of feedback payloads.

**P3.7.3 Quality assessment**
- [ ] Define versioned quality dimensions and explicit policy configuration.
- [ ] Calculate rates only from eligible labeled outcomes; expose sample size and confidence/uncertainty.
- [ ] Separate functional quality, safety integrity, reliability, efficiency and evidence freshness.
- [ ] Detect regressions and stale provenance; generate review recommendations.
- [ ] Require human approval for ordinary deprecation/rollback; allow documented immediate revoke for integrity/security violations.

**P3.7.4 Evolution loop**
- [ ] Feed validated feedback into Experience/Assessment and future Candidate proposals.
- [ ] Do not auto-promote a Skill from one successful Run or a high aggregate score.
- [ ] Add quality history, release comparison, regression alerts and review queue to Workbench.
- [ ] Add E2E tests for improvement, regression, stale evidence, revoke and rollback.

**P3.7 exit criteria**
- Every outcome is attributable to exact Skill and Memory versions.
- Quality results are reproducible, versioned and sample-aware.
- Degradation creates actionable governance work, not silent mutation.
- A subsequent Candidate revision can cite feedback and prior Release outcomes.
- The full lifecycle can be demonstrated from Run to revised Release.

## 6. Cross-cutting engineering rules

### API and transaction
- Use explicit command endpoints for state transitions; do not expose generic status patching.
- Check authenticated actor, organization, owner, current Agent scope and revocation on every command.
- Lock source and aggregate rows in a deterministic order where concurrent mutation is possible.
- Persist state change, decision, event and audit record in one transaction.
- Use expected version/revision and return 409 for stale commands.
- Use idempotency keys for create/install/feedback commands that may be retried.
- Bound all list pagination and payload sizes.

### Database and migrations
- Prefer append-only revision/decision/evaluation/feedback records over mutable JSON blobs.
- Use composite foreign keys to enforce organization and aggregate ownership.
- Add database CHECK constraints for lifecycle states and version/hash shape.
- Every migration must pass upgrade, downgrade and re-upgrade on PostgreSQL 16.
- Never delete historical Run, decision, release or audit provenance as a side effect of a user-facing delete.

### Security and privacy
- Fail closed on missing identity, expired/revoked grants, unknown states, unsupported schema/source types, resolver exceptions and hash mismatch.
- Authorization before ranking, serialization, package download and Runtime dispatch.
- No implicit cross-Agent or cross-organization access.
- No copied raw prompt/provider/tool payloads, secrets, credentials or customer Deliverable bodies.
- Skill instructions and scripts are untrusted; Sandbox remains the execution boundary.
- Audit metadata must be useful but must not reproduce sensitive content.

### Observability and operations
- Correlate every command and Runtime use with organization, actor, task/run, aggregate ID, revision/version and trace ID.
- Emit success audit only after the operation is committed and effective.
- Record safe failure reason codes without leaking private resource existence.
- Provide metrics for retrieval rejection, Evidence invalidation, install/revoke latency, Skill use, outcome labels and quality drift.

### Web and Workbench
- Extend the existing Capability Evolution Workbench.
- Organization switching must clear selected record, filters and stale requests.
- Every list/detail/action has loading, empty, error, forbidden and conflict states.
- Destructive operations require confirmation and reason.
- Display provenance, revision, integrity, evaluation and approval separately; never collapse them into one green “approved” badge.

## 7. Recommended PR and dependency sequence

Keep each PR narrow, independently testable and stacked only when its dependency is merged or deliberately pinned.

1. **P3.3 closeout PR A:** PR #48 evidence mutation PostgreSQL test; add missing/deleted/unsupported/resolver-error coverage and fix any production fail-closed defects.
2. **P3.3 closeout PR B:** Memory delete/invalidation/retention API, model and migration.
3. **P3.3 closeout PR C:** Memory management Workbench UI and browser acceptance.
4. **P3.4 PR A:** Candidate lifecycle contract, revision commands and detail/review API.
5. **P3.4 PR B:** isolated Candidate Evaluation aggregate, Sandbox runner and immutable reports.
6. **P3.4 PR C:** Candidate review/evaluation/approval Workbench.
7. **P3.5 PR A:** package schema, registry, deterministic packager and immutable Release records.
8. **P3.5 PR B:** publication governance, Agent install/upgrade/uninstall/rollback.
9. **P3.5 PR C:** Runtime discovery, pinned Run snapshots, revoke and Sandbox E2E.
10. **P3.6 PR A:** Capability identity, ownership and share grants.
11. **P3.6 PR B:** Agent assignment and evidence-backed proficiency/Role fit.
12. **P3.6 PR C:** sharing/capability Workbench UI and cross-org/Agent security tests.
13. **P3.7 PR A:** Run attribution and outcome feedback records/API.
14. **P3.7 PR B:** quality assessment snapshots, policy and regression detection.
15. **P3.7 PR C:** evolution operations UI and complete lifecycle E2E/demo.

Do not start P3.5 Runtime integration before Candidate evaluation and approval contracts are stable. Do not start P3.6 sharing before immutable Release and explicit assignment exist. Do not start P3.7 scoring before version attribution and outcome labeling exist.

## 8. Definition of Done for every PR

A PR is not complete because code compiles or a dashboard renders. Require:

- [ ] Scope and non-goals stated in PR description.
- [ ] ADR/schema/API contract updated before or alongside implementation.
- [ ] Migration upgrade/downgrade/re-upgrade passes on PostgreSQL 16.
- [ ] Unit and API tests cover valid, invalid, unauthorized, stale and idempotent paths.
- [ ] PostgreSQL integration tests cover transaction races and isolation where relevant.
- [ ] Runtime/Sandbox E2E covers the actual security boundary, not only mocked service calls.
- [ ] Web build and browser acceptance pass for user-facing work.
- [ ] Desktop package and Compose Smoke pass when shared runtime contracts or deployment topology change.
- [ ] Audit assertions prove success events are atomic and rejected operations do not emit success.
- [ ] No permission, Tool grant, budget or Agent configuration side effect outside the PR's explicit contract.
- [ ] CI is green on the exact PR head SHA; no pending/cancelled check is treated as success.
- [ ] Human review accepts security, privacy, lifecycle and rollback behavior before merge.

## 9. Risks and explicit non-goals

- **Do not overbuild a generic plugin marketplace.** P3.5 is an internal, governed Skill registry and explicit Agent distribution path first.
- **Do not equate Skill with Tool.** A Skill can describe a procedure but cannot grant executable operations.
- **Do not use Memory as training data by default.** Memory is authorized runtime context; Experience/Evidence is the learning source; Skill promotion has separate gates.
- **Do not use vector similarity as authorization or evidence integrity.**
- **Do not add autonomous self-approval.** Agents may propose and report; humans govern.
- **Do not claim calibrated quality scores without a labeled baseline.**
- **Do not silently migrate or expose legacy owner-scoped records.**
- **Do not let revocation rewrite in-flight Run history.** New dispatch is blocked; historical snapshots remain immutable.

## 10. First implementation gate

After this planning document is reviewed:

1. Revalidate PR #48's CI and complete its missing Evidence cases.
2. Inspect and freeze the exact P3.3 Memory deletion/invalidation semantics and API schema.
3. Implement P3.3 backend integrity/deletion first, then UI.
4. Only after P3.3 closeout is merged, begin the P3.4 Candidate governance implementation against the existing Candidate aggregate and policy registry.

The first implementation PR must not include Skill Release, sharing or quality scoring. This keeps the Memory trust boundary closed before any capability becomes distributable.
