# ADR-0008: Versioned Role Capability Requirements

- **Status:** Proposed
- **Date:** 2026-12-06
- **Decision owners:** OrgOS architecture
- **Scope:** Organization role requirements, Agent-role matching inputs, and future capability-gap analysis
- **Related:** ADR-0001 (organization identity), ADR-0006 (security and trust boundaries), Phase 2.1 Agent capability model and dispatch

## Context

OrgOS currently has two distinct capability-related concepts:

1. Agent Capability Registry records describe capabilities associated with an Agent, including `code`, `proficiency` (1-5), `verified`, `status`, and evidence.
2. Tasks may declare `required_capabilities` with a capability code and minimum proficiency for dispatch eligibility.

The Role domain currently describes organizational responsibility and a risk ceiling, but does not define a structured capability requirement contract. Consequently, the system cannot calculate an evidence-backed Agent-to-Role fit or a defensible organization-wide role capability gap.

A Task's required capabilities are task-specific execution prerequisites. They must not be silently interpreted as the complete capability standard for the Role that owns the task.

## Decision

Introduce a **versioned Role Capability Requirement** contract as a separate domain concept. Keep it separate from Agent capability claims, Agent verification evidence, Task requirements, and authorization grants.

The initial contract is:

- `role_id`: owning Role.
- `capability_code`: stable capability taxonomy key.
- `minimum_proficiency`: integer from 1 to 5.
- `requirement_level`: `required` or `preferred`.
- `verification_required`: whether only active, verified Agent capability records can satisfy the requirement.
- `weight`: positive bounded weight used only for explainable fit scoring of preferred requirements; required requirements remain hard gates.
- `rationale`: human-readable explanation of why the Role needs the capability.
- `effective_from` / `effective_until`: validity window.
- `version`: immutable version of the Role requirement set.

Requirement sets are published as immutable versions. Editing a published set creates a new version; historical matching results retain the exact requirement version they evaluated.

## Matching semantics

1. Resolve the Role and one published requirement-set version within the same organization.
2. Evaluate every `required` requirement as a hard gate. A missing, inactive, insufficient-proficiency, or verification-ineligible capability is an unmet requirement.
3. Evaluate `preferred` requirements as weighted fit signals. They never turn an otherwise ineligible Agent into an eligible one.
4. Return a structured explanation per requirement: satisfied, missing, inactive, unverified, or below proficiency, with the matched Agent capability record reference where applicable.
5. Produce a versioned, time-stamped match snapshot. Do not silently recompute old snapshots against newer requirements or capability records.
6. Matching is advisory organizational information. It does not assign a Role, dispatch a Task, grant a tool, change a risk ceiling, or authorize execution.

The first version uses deterministic rules. An LLM may help draft rationale or suggest taxonomy mappings in a later phase, but it cannot decide whether a requirement is satisfied.

## Trust and authorization boundaries

- Agent self-declaration is not trusted verification evidence.
- A requirement marked `verification_required=true` is satisfied only by an active and verified capability record.
- Even when verification is not required, the result must identify the evidence grade and must not imply trusted competence.
- A Role match is not an authorization grant. Existing role risk ceilings, Agent grants, task dispatch filters, approvals, and server-side Tool Runtime policy remain authoritative.
- Organization ownership is derived from the authenticated server-side context and validated foreign-key relationships, never trusted from an Agent or client payload.
- Requirement creation, publication, version supersession, and verification changes must be auditable.

## Data ownership and separation

The following concepts remain separate:

| Concept | Meaning | Authority |
|---|---|---|
| Role responsibility | What the organizational role is accountable for | Role definition |
| Role capability requirement | What capability profile the role expects | Published requirement set |
| Agent capability record | What an Agent declares it can do | Agent Capability Registry |
| Capability verification | Whether evidence has been reviewed | Authorized verifier + audit record |
| Role match snapshot | How one Agent compares with one requirement version | Deterministic matching service |
| Task required capabilities | What a specific task needs to be dispatched | Task definition |
| Authorization grant | What actions an identity may perform | Security/policy control plane |

No table should merge Role requirements and Agent capability records.

## Consequences

### Positive
- Role expectations become machine-readable and versioned.
- Matching and capability-gap analysis become explainable and reproducible.
- Task-level requirements remain focused on execution needs.
- Future UI can distinguish organizational fit from dispatch eligibility.

### Costs and constraints
- Requires a governed capability taxonomy and migration/versioning policy.
- Matching snapshots need explicit staleness semantics.
- Requirement publication and verification need authenticated actors and audit coverage before public multi-user exposure.
- Proficiency scales require shared definitions and calibration; numeric equality alone does not prove equivalent competence across capability codes.

## Alternatives considered

- **Reuse Task.required_capabilities as Role requirements:** rejected because task prerequisites are narrower and vary by task.
- **Store requirements in Role.responsibility text:** rejected because text is not a stable, queryable, versioned contract.
- **Merge requirements into Agent Capability Registry:** rejected because expected capability and observed capability have different owners, lifecycle and trust semantics.
- **Use an LLM score as the source of truth:** rejected because eligibility and evidence satisfaction must be deterministic and auditable.

## Rollout plan

1. Approve this ADR and the taxonomy/proficiency semantics.
2. Add read-only domain/schema design and validation examples.
3. Implement requirement-set authoring and publication with audit/version guarantees.
4. Implement deterministic match snapshots and stale-state reporting.
5. Add organization gap views using published requirement versions and verified Agent evidence.
6. Integrate with dispatch only as a separate advisory signal; preserve existing dispatch hard filters and authorization checks.

## Open questions before implementation

- Is the capability taxonomy global, organization-scoped, or a governed global baseline with organization extensions?
- Who may author, approve, publish, and retire Role requirement sets?
- What calibration rubric defines proficiency levels 1-5 per capability?
- Should preferred requirement weights be normalized within each Role version, or should the service normalize them at evaluation time?

No production schema, API, or runtime behavior is changed by this proposed ADR.
