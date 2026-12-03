# CE-2.1: Skill Candidate Foundation

## Status

- Status: planned implementation slice; branch is stacked on the CE-1 implementation head.
- Parent foundation: CE-1 Experience and reference-only evidence.
- Scope: owner-scoped, reviewable Skill Candidate artifacts derived from accepted Experiences.
- Runtime effect: none. A Candidate is not an executable Skill, package, Agent capability, Tool grant, or configuration update.

## Product boundary

CE-1 records what happened during a real Agent Run. CE-2.1 introduces a controlled proposal layer that describes a reusable procedure without executing it.

The lifecycle is:

`candidate -> evaluating -> evaluated -> approved`

A Candidate may instead transition to `rejected`. Release, installation, deprecation, runtime selection, and capability grants are later phases and are explicitly excluded.

Evaluation and approval are separate decisions. Passing evaluation does not approve a Candidate; approval does not release or activate it.

## Candidate content contract

Each Candidate revision is a complete, content-hashed snapshot containing:

- `name`: stable, human-readable procedure name.
- `description`: intended outcome and boundary.
- `trigger`: when the procedure is applicable.
- `prerequisites`: required context and preconditions.
- `steps`: ordered, explicit procedure steps.
- `failure_modes`: known failure conditions and safe stop/escalation behavior.
- `evaluation_cases`: input conditions and expected observable outcomes.
- `source_experience_ids`: provenance links to accepted Experiences.

Candidate content must not contain copied provider messages, prompts, raw Tool inputs/outputs, or deliverable bodies. Source Experience evidence remains reference-only under CE-1.

## Ownership and provenance

- Candidate owner is derived from the authenticated human actor and must match every linked Experience owner.
- Candidate organization and Agent scope must match every source Experience.
- Only accepted Experiences can be attached.
- Source links are append-only for a Candidate revision. Changing the source set creates a new revision rather than rewriting provenance.
- Every mutation revalidates source status, ownership, organization, and current Agent scope. A source that is no longer accepted blocks evaluation and approval.
- Organization administrator privileges do not grant access to personal Candidates.

## Lifecycle and concurrency

- Every transition is a server-side command with an explicit allowed-from / allowed-to matrix.
- Mutations require an expected version and increment the version atomically.
- Concurrent or stale transitions return a conflict and do not emit a success audit event.
- Evaluation results are immutable records tied to the exact Candidate content hash and evaluator version. Revisions invalidate prior evaluation results.
- Approval is an owner-level governance decision, separately audited from evaluation.

## First implementation slice

1. Add Candidate and CandidateSourceExperience persistence with organization/owner scope, immutable revision content, content hash, status, and optimistic version.
2. Add owner-scoped list/detail/create/update APIs. Do not accept owner identity from request bodies.
3. Add lifecycle transition API and audit events for creation, revision, evaluation-state transition, approval, and rejection.
4. Enforce accepted-source eligibility, owner matching, Agent scope, organization matching, and source revalidation on every mutation.
5. Add PostgreSQL concurrency and authorization tests, including stale version and source-status race cases.
6. Add web read/review surface only after the API contract is stable.

## Explicit non-goals

- LLM-based generation from raw conversation or provider transcripts.
- Automatic Skill generation or promotion.
- Skill Package registry, portable package export, installation, or release.
- Executing Candidates in production Agent Runtime.
- Modifying Agent configuration, Tool grants, budgets, or permissions.
- Team-shared or organization-owned memory.
- Vector search or semantic deduplication.

## Acceptance criteria

- Migration upgrade/downgrade and Alembic model parity pass on PostgreSQL 16.
- Owner, organization, and Agent scope isolation is enforced on list, detail, and mutation paths.
- Only accepted Experiences owned by the same human and in the same organization/Agent scope can be linked.
- Source provenance is immutable per Candidate revision and content-hashed.
- Lifecycle transitions are validated server-side and protected by optimistic concurrency.
- Evaluation and approval are distinct gates; approval has no runtime side effect.
- Audit events are emitted atomically with successful mutations and never for rejected stale transitions.
- Ruff, full pytest including PostgreSQL concurrency, Web build, Desktop package, and Compose Smoke pass on the same head.
