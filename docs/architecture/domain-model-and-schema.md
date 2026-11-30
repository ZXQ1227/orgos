# Domain Model & Database Schema

## Core aggregates
Organization, Goal, Function, Role, Agent, Task, Run, Approval, Budget, Skill, SkillVersion, Evaluation, AuditEvent and Artifact.

## Task lifecycle
backlog -> ready -> running -> blocked/review/failed/cancelled; review -> done/ready/failed. Done and cancelled are terminal. Failed may be retried through ready.

## Persistence principles
PostgreSQL is the source of truth for business state. Redis is ephemeral coordination/cache. Orchestrator checkpoint storage is execution state. Artifacts live in S3-compatible object storage and are referenced by immutable IDs.

## Initial relational tables
organizations, goals, functions, roles, agents, tasks, task_dependencies, runs, approvals, budgets, skills, skill_versions, evaluations, audit_events, artifacts.

## Required invariants
- Every task belongs to an organization and has acceptance criteria.
- Every running task has an accountable assignee and active run.
- A run is idempotently addressable and records resource consumption.
- Approval binds to an exact action hash, scope and expiry.
- Approval consumption must be atomic with the protected side effect or an idempotent execution record.
- Released skill versions are immutable.
- Audit events are append-only.
