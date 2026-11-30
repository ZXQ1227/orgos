# Agent, Role & Skill Specification

## Role
A role defines mission, responsibilities, decision authority, inputs, outputs, escalation rules, KPIs and allowed tool categories. Roles are stable organizational contracts, not prompts.

## Agent
An agent is an execution identity configured with a role, model/provider policy, context assembly, memory access, skill set, tool grants, budget and runtime limits. Agents do not grant themselves permissions.

## Skill
A skill is a versioned procedure with trigger, prerequisites, steps, examples, failure modes, evaluation cases and provenance. Portable baseline: a directory with SKILL.md frontmatter (name, description) and optional scripts/references/assets.

## Skill lifecycle
candidate -> evaluated -> approved -> released -> deprecated. Released versions are immutable. Learning proposes candidates; evaluation and governance decide promotion.

## Required agent envelope
Identity (agent_id, role_id, organization_id); objective (task_id, outcome, acceptance criteria); context (permitted memory/artifact refs); capabilities (tools and skill versions); limits (steps, time, cost); safety (risk policy, approvals, data boundary); observability (trace_id, run_id, audit correlation).

## Approval boundary
The agent may request approval but cannot mint or assert approval evidence. The trusted control plane resolves a persisted, unexpired, unrevoked, unconsumed grant for the exact action hash and scope before dispatch.
