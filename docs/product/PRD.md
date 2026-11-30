# OrgOS Product Requirements Document

## Product thesis
OrgOS is a directly usable, highly autonomous AI company runtime. A user provides a business goal; OrgOS turns it into an organization-shaped operating plan, assigns work to accountable roles and agents, executes within explicit limits, verifies deliverables and learns from measured outcomes.

## Users
- Founder/operator: define goals, approve risk, inspect cost, intervene and accept outcomes.
- Functional leader: translate strategy into measurable plans and supervise a function.
- Specialist agent: execute bounded work using approved tools and versioned skills.

## Core loop
1. Intake: capture goal, constraints, deadline, budget and acceptance criteria.
2. Strategy: clarify assumptions, propose options and expected outcomes.
3. Organization: create temporary or persistent functions and roles.
4. Planning: decompose objectives into dependency-aware tasks.
5. Assignment: choose role/agent by capability, workload, risk and cost.
6. Execution: run tools in isolated workspaces with checkpoints and budgets.
7. Verification: test deliverables against acceptance criteria; request review when needed.
8. Delivery: present artifacts, evidence, decisions and remaining risks.
9. Learning: update skill candidates only from evaluated traces and approved changes.

## Autonomy policy
Autonomy is graduated by risk. Low-risk reversible internal work may run automatically. Medium-risk work requires policy checks and bounded budgets. High/critical risk actions require explicit human approval; prohibited actions are denied.

## MVP outcomes
Goal intake and task decomposition; role-based assignment; durable task/approval/budget/audit state; bounded worker tools in isolated workspace; evaluation before delivery or skill promotion.

## Non-goals
Unrestricted self-replication, autonomous payments/legal commitments/public communications, unbounded shell/browser access or automatic production self-modification.
