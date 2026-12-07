# Role Capability Requirements & Agent Matching Design

- **Status:** Design proposal, implementation not started
- **Related ADR:** [ADR-0008](./phase-0/adr/0008-role-capability-requirements.md)
- **Related product foundation:** [Phase 2.1 Agent capability model and explainable task dispatch](../product/phase-2-1-agent-capabilities-dispatch.md)

## 1. Problem and boundary

OrgOS already stores Agent capability records and task-specific required capabilities. The Role model does not yet have a structured capability requirement set.

This design adds an organizational expectation layer without conflating it with what an Agent claims, what has been verified, what a Task needs, or what an identity is authorized to do.

In scope:
- Define versioned capability requirements for a Role.
- Evaluate an Agent against one published Role requirement version.
- Explain every satisfied and unmet requirement.
- Aggregate Role requirements and Agent evidence into an organization capability coverage view.

Out of scope:
- Automatically changing Agent roles or permissions.
- Granting tool access or changing risk ceilings.
- Replacing task-level dispatch eligibility.
- Automatically verifying capabilities or promoting Skill candidates.
- Using LLM judgments as authoritative match decisions.

## 2.0 Relationship at a glance

```mermaid
flowchart LR
  R[Role] --> RS[Published Role Requirement Set vN]
  RS --> REQ[Expected capability requirements]
  A[Agent] --> AC[Agent Capability Registry]
  AC --> E[Evidence reference + proficiency + verification + status]
  REQ --> M[Deterministic Role-Agent Matcher]
  E --> M
  M --> S[Immutable match snapshot + explanations]
  T[Task required capabilities] --> D[Task dispatch hard gates]
  S -. advisory context only .-> D
  G[Authorization grants / approvals / risk policy] --> D
```

**Demand and supply stay separate.** Role requirements describe organizational expectations; Agent records describe observed or declared capability; the matcher creates a third, derived record. The assigned Role is not evidence of qualification. A Role match is not dispatch authorization.

## 2. Domain model

### 2.1 Capability taxonomy entry

A capability code is a stable machine key, not a free-form display label.

Proposed taxonomy metadata:
- `code`: immutable canonical key, e.g. `research.synthesis`.
- `display_name`: localized human-readable label.
- `description`: scope and non-goals.
- `proficiency_rubric`: definitions for levels 1-5.
- `parent_code`: optional taxonomy hierarchy.
- `status`: draft, active, deprecated.
- `taxonomy_version`: version of the governed taxonomy.

A taxonomy alias may map an old code to a canonical code, but matching must record the mapping version and must not silently rewrite historical Agent records.

### 2.2 Role requirement set

A Role has one or more immutable requirement-set versions.

Proposed fields:
- `id`, `organization_id`, `role_id`
- `version`, `status`: draft, published, superseded, retired
- `taxonomy_version`
- `created_by`, `published_by`
- `created_at`, `published_at`
- `effective_from`, `effective_until`
- `change_reason`

The Role points to its current published version through a controlled domain relationship. A published version is immutable. New edits create a draft successor and publishing it supersedes the prior current version without deleting historical records.

### 2.3 Requirement item

Each requirement item belongs to exactly one requirement-set version.

| Field | Type / constraint | Meaning |
|---|---|---|
| capability_code | taxonomy FK/reference | Required capability |
| minimum_proficiency | integer 1-5 | Minimum expected level |
| requirement_level | required / preferred | Hard gate vs weighted signal |
| verification_required | boolean | Whether verified evidence is mandatory |
| weight | positive bounded decimal | Relative weight for preferred fit |
| rationale | bounded text | Why the capability matters |

Uniqueness: one capability code per requirement-set version in v1. If future roles need alternatives (A OR B), model an explicit requirement group with AND/OR semantics rather than duplicate rows or overloaded text.

### 2.4 Match snapshot

A match snapshot is immutable evaluation output:
- `organization_id`, `role_id`, `agent_id`
- `requirement_set_version_id`
- `agent_capability_snapshot` or references plus stable version/hash
- `matcher_version`
- `evaluated_at`
- `eligibility`: eligible / ineligible / insufficient_evidence
- `required_satisfied_count`, `required_total`
- `preferred_score`, `preferred_weight_total`
- `explanations[]`: requirement ID, result code, matched capability reference, observed proficiency, observed verification/status, reason
- `input_fingerprint`: stable digest of all evaluation inputs

Do not overwrite a prior match snapshot. A new evaluation creates a new snapshot. A snapshot is stale if the current Role requirement version, taxonomy version, or relevant Agent capability inputs differ from its recorded fingerprint.

## 3. Deterministic evaluation

### 3.1 Evidence eligibility

For a requirement:
- Missing Agent record => `missing`.
- Agent record status is not active => `inactive`.
- Required proficiency is not met => `below_proficiency`.
- `verification_required=true` and record is not verified => `unverified`.
- Otherwise => `satisfied`.

All checks are organization-scoped. A capability record from another organization can never satisfy a requirement.

### 3.2 Role eligibility

- Every `required` item must be `satisfied`.
- Any unmet required item makes the Agent ineligible for this Role version.
- If the required set is fully met but evidence is incomplete for an optional/preferred item, the Agent remains eligible and the preferred score reflects only the defined scoring rule.
- If no required items exist, eligibility is eligible only when the Role version is published and valid; the result must explicitly say that no hard capability gates were configured.

### 3.3 Preferred score

For satisfied preferred items, use a weighted normalized score:

`preferred_score = sum(weight_i * proficiency_i / 5) / sum(weight_i)`

Only preferred items participate. If there are no preferred items, return `null`, not zero. Missing preferred capabilities contribute zero to the numerator but remain visible in explanations. Do not use this score to override a failed required item.

No probabilistic LLM scoring is used in v1. The score is a transparent coverage indicator, not a prediction of job performance.

## 4. Capability verification and proficiency

- Agent capability records remain the source of observed proficiency and verification state.
- The Role requirement sets the expected minimum, not the Agent's proficiency.
- Verification requires an authorized actor and evidence reference; the Agent cannot verify itself.
- Verification changes and revocations are auditable and invalidate future freshness of affected match snapshots.
- Proficiency 1-5 must have a documented rubric per capability code. Until a rubric exists, numeric proficiency is a declared rating and should be displayed as such, not as calibrated objective skill.

## 5. Relationship to Task dispatch

Task requirements and Role requirements answer different questions:

- Role: what capability profile is expected for this organizational responsibility?
- Task: what is required to safely and successfully perform this specific unit of work?

Dispatch continues to apply existing hard constraints, including organization scope, dispatch status, role binding when present, role risk ceiling, active verified task-required capabilities, and capacity constraints.

A Role match:
- may be shown as contextual evidence to a human dispatcher;
- must not satisfy a missing Task requirement;
- must not bypass risk, grant, approval, capacity or authorization checks;
- must not automatically reassign an Agent or change a Task owner.

If a task is created from a Role-owned workflow template in the future, its task requirements may be initialized from a deliberate snapshot of that Role version. They must then be independently reviewable and editable, and retain provenance to the source version.

## 6. Organization capability gap

Aggregate against a selected published Role requirement version, not against free-text responsibilities.

For each required capability:
- demand: number of active Role positions/slots requiring it (if position counts exist); otherwise show Role requirement count, not fabricated headcount demand.
- coverage: number of distinct Agents with active, verified, proficiency-satisfying capability records.
- gap: demand minus coverage only when both units are comparable and position/assignment data is authoritative.

Until OrgOS models approved headcount/position slots, show:
- Roles requiring the capability.
- Requirement level and minimum proficiency.
- Distinct Agents with verified matching capability.
- Roles with no eligible Agent match.
- Data freshness and evidence coverage.

Do not label simple counts as staffing shortages. Multiple Agents may be assigned to one Role and one Agent may satisfy multiple Roles, so unique Agent count is not interchangeable with position demand.

## 7. API outline (not approved for implementation)

Potential endpoints:
- `GET /organizations/{org}/roles/{role}/capability-requirement-sets`
- `POST /organizations/{org}/roles/{role}/capability-requirement-sets` (draft)
- `POST /organizations/{org}/roles/{role}/capability-requirement-sets/{version}/publish`
- `POST /organizations/{org}/roles/{role}/matches` (evaluate Agent against published version)
- `GET /organizations/{org}/roles/{role}/matches/latest`

All writes require authenticated actor authorization, organization scope enforcement, audit events, optimistic concurrency, and immutable published versions. Match evaluation is read-like but creates an auditable immutable snapshot and must be rate-limited.

## 8. Suggested relational shape (not a migration)

- `capability_taxonomy`
- `role_capability_requirement_sets`
- `role_capability_requirements`
- `role_agent_match_snapshots`
- `role_agent_match_explanations` (or JSON explanation payload if query requirements remain modest)

Unique constraints:
- taxonomy: `(taxonomy_version, code)`
- requirement set: `(organization_id, role_id, version)`
- requirement item: `(requirement_set_id, capability_code)`
- match snapshot: indexed by `(organization_id, role_id, agent_id, evaluated_at)`

Foreign keys must preserve organization consistency. Published requirement sets and match snapshots are append-only from the application's perspective.

## 9. Rollout gates

### Gate A: domain semantics
- Approve taxonomy ownership and extension policy.
- Define proficiency rubric governance.
- Define role requirement author/publisher permissions.
- Agree on preferred scoring and snapshot staleness rules.

### Gate B: persistence and service
- Add schema and migrations only after Gate A.
- Add domain invariants and cross-organization negative tests.
- Add publish concurrency and immutability tests.
- Add deterministic matcher tests for missing, inactive, unverified, low-proficiency, satisfied and stale cases.

### Gate C: product experience
- Role editor for draft requirement sets and version history.
- Agent match detail with per-requirement explanations.
- Organization coverage view with explicit denominators and freshness.
- Human review and audit trail for publication and verification changes.

### Gate D: dispatch integration
- Display Role fit as advisory context only.
- Prove Task required-capability hard gates remain independent.
- Prove Role matching cannot grant permissions or bypass risk and approval enforcement.

## 10. Acceptance criteria for the design phase

- Role requirement set is separate from Agent capability records and Task requirements.
- Published versions are immutable and historically reproducible.
- Required requirements are hard gates; preferred requirements are weighted advisory signals.
- Every match outcome includes per-requirement explanations and input fingerprint.
- No role match can grant authorization or bypass dispatch constraints.
- Capability gap views do not claim headcount shortage without authoritative position/slot data.
- No production API, schema, migration or runtime behavior changes in this design phase.
