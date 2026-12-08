# P3.4.4 Evaluation Report and Human Final Decision

## Goal and boundary

P3.4.4 turns a completed P3.4.3 Evaluation into a reviewable, reproducible decision package. It does not execute a Candidate, publish a Skill, grant a Tool, or mutate an Agent capability.

A human decision of `approved_for_release` means only that this exact Candidate revision may enter the separate P3.5 Skill Release workflow. It is not a Release and confers no runtime permission.

## Scope

1. An immutable, deterministic Evaluation Report snapshot.
2. A revision-aware diff bound to the exact evaluated revision and its immediate predecessor.
3. Human review and final decision with reviewer/author separation.
4. Append-only decision history, audit events, idempotency and optimistic concurrency.
5. API and workbench presentation of report, checks, revision diff, and decision state.

## Report contract

A report is pinned to:

- organization, Candidate, immutable revision ID and revision number;
- Candidate content hash;
- Evaluation ID, terminal status, result hash;
- suite version/hash and synthetic fixture-set hash;
- report schema version and deterministic report hash.

The report contains the mandatory check summary, failed-check diagnostics, evaluation limitations, source provenance, and a deterministic JSON-path revision diff against revision N-1 (empty for revision 1). It does not contain model-generated scores or claims of semantic correctness. The report is created idempotently and becomes immutable after persistence.

Only the Candidate owner and an explicitly delegated, currently active named reviewer may read the report. Organization admin status alone does not bypass this boundary.

## Human decision contract

Allowed decisions:

- `approved_for_release`: permits this exact revision to enter P3.5 Release preparation only. Requires Evaluation status `passed`.
- `changes_requested`: closes this review with actionable human feedback; the owner must author a new immutable revision and obtain a new Evaluation.
- `rejected`: final rejection of this evaluated revision.

Every decision is bound to the exact Evaluation, report hash, Candidate revision ID/number and content hash. It records the human issuer/subject, timestamp, reason, idempotency key and request hash. A reviewer must be a different human from the Candidate author/owner and must hold an active explicit review grant at decision time. Admin privilege does not override this rule.

A decision is append-only and unique per Evaluation. Repeated submission with the same idempotency key and identical request returns the original decision; reuse with different content conflicts. A stale report hash, revision, or Evaluation snapshot conflicts. Revoked grants cannot be used for a new decision.

## State and release boundary

- Only terminal Evaluations can be reviewed.
- `approved_for_release` is allowed only for `passed`.
- `inconclusive` and `invalidated` cannot be approved.
- `changes_requested` and `rejected` never mutate the Candidate revision.
- P3.4.4 does not change Candidate status, create a Skill Release, publish a Skill, grant Tools, or write AgentCapability.
- P3.5 must independently re-check the approved decision, exact revision/content hash, current authorization and release policy before creating a Release.

## Security and integrity

- Every read and write is organization-scoped and Candidate-scoped.
- Owner and active named reviewer are the only eligible human actors; no implicit admin bypass.
- Report and decision rows are protected by database immutability triggers.
- Foreign keys bind report and decision to the exact Evaluation/Candidate/revision within one organization.
- Decision creation locks the Evaluation and Candidate, verifies report/result/revision hashes, checks current grant state, then writes decision and audit event in one transaction.
- No external side effects or Tool calls are introduced.

## Explicit non-goals

- LLM-as-judge or model-generated quality scores.
- Candidate execution, live customer data, production credentials, connectors or Tool invocation.
- Skill Release, publication, rollout, rollback or runtime capability grants.
