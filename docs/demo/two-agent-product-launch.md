# OrgOS End-to-End Demo: A Two-Agent Product Launch Team

This walkthrough demonstrates one complete, human-governed workflow using the existing OrgOS product surfaces:

**Goal → AI plan → human approval → tasks → capability-based dispatch → Agent runs → deliverables → operator review**

It uses two specialist Agents in a sequential, operator-mediated handoff. The second task is created after the first deliverable has been reviewed, so the accepted findings can be included in its task description. It is designed to be run against a local OrgOS instance, not a prerecorded animation.

> **Demo boundary:** The scenario uses illustrative company and task data. Model-generated plans and deliverables are not guaranteed to be correct. Human review remains part of the workflow. The current local-development identity model is not suitable for public multi-tenant deployment.

## What you will see

| Stage | Product surface | What happens |
|---|---|---|
| 1. Company setup | Company workspace | Create a small AI product studio and its roles |
| 2. Agent setup | Agent roster | Register two Agents and verify their capabilities |
| 3. Goal intake | Goals | Define a concrete launch objective |
| 4. Planning | AI Planning & Approval | Generate, inspect, edit and approve a task plan |
| 5. Work creation | Plan application | Convert the approved plan into a persisted research task |
| 6. Dispatch | Dispatch workspace | Compare eligible Agents and confirm assignments |
| 7. Execution | Execution Console | Create and monitor durable Agent runs |
| 8. Review | Run Inspector | Inspect events, model turns, costs and deliverables; accept or revise the work |

## 0. Start OrgOS

Follow the repository Quick Start in the root README. Start the API, database, workers and web console, then open the local web app.

For a real model-backed run, configure both planning and Agent runtime provider settings in the root `.env`:

- `PLANNER_API_KEY` and `PLANNER_MODEL` for AI plan generation.
- `AGENT_RUNTIME_API_KEY` and the provider/model configuration used by Agent Runtime.
- If token-cost governance is enabled, configure both input and output token prices. Otherwise, usage may be recorded as unpriced.

The planner and Agent Runtime are separate provider integrations. A working planner configuration does not, by itself, configure Agent execution.

Use only a trusted local development environment. Do not expose this instance or the experimental sandbox to untrusted networks.

## 1. Create the demo company

Open the Company Workspace (`/`) and create:

- **Company:** Northstar Studio
- **Slug:** `northstar-studio`
- **Description:** A small AI-native product studio validating an open-source developer product.

Create two departments: Product and Research.

Create two roles. Keep the risk ceiling at `low` for this walkthrough:

| Role name | Code | Responsibility |
|---|---|---|
| Research Analyst | `research_analyst` | Analyze user needs, alternatives and evidence |
| Product Strategist | `product_strategist` | Turn research findings into product positioning and a launch brief |

The role code is used by the planner when proposing task ownership.

## 2. Register two specialist Agents

In **Agent 名册**, create:

| Agent | Role | Provider / model |
|---|---|---|
| Atlas · Research | Research Analyst | Your configured Agent Runtime provider/model |
| Nova · Product | Product Strategist | Your configured Agent Runtime provider/model |

Make sure both Agents are in a dispatchable state and dispatch is enabled.

In **调度工作台 → Agent 能力**, register these capabilities:

| Agent | Capability code | Proficiency | Evidence example |
|---|---|---:|---|
| Atlas · Research | `research.synthesis` | 4 | Completed structured research summaries |
| Nova · Product | `product.positioning` | 4 | Produced product positioning briefs |

Submit the evidence and use the verification action to verify each capability. Capability registration alone is not enough: unverified capabilities do not satisfy dispatch requirements.

## 3. Define the company goal

In **经营目标**, create:

**Goal:** Prepare the OrgOS public developer preview

**Description:**

Prepare a clear, evidence-conscious public preview for OrgOS. Identify the target developer audience and their unmet needs, then turn the findings into a focused product positioning and launch brief. Keep all claims aligned with capabilities that exist in the current repository.

Suggested success metrics:

- A concise target-user and problem analysis is delivered.
- Product positioning is supported by the analysis.
- The launch brief distinguishes shipped capabilities from roadmap items.
- Every deliverable is reviewable by a human operator.

## 4. Generate and approve the AI plan

Open **AI 计划审批** (`/planning`):

1. Select the goal created above.
2. Add context: `Focus on open-source developers building multi-agent systems. Do not claim autonomous self-improvement, production-grade sandbox isolation, or exactly-once external side effects as shipped capabilities.`
3. Generate the AI plan.
4. Review the interpretation, assumptions, risks, task descriptions, role assignments, acceptance criteria and dependencies.
5. Edit the proposal if necessary.
6. Approve the exact current plan version.
7. Apply the approved plan to create persisted tasks.

The planner proposes work; it does not autonomously start Agent execution. Approval is bound to the exact plan content version, and applying it creates tasks rather than launching runs.

### Expected task shape

The model may phrase tasks differently. Keep the generated plan focused on the first research task. The second task will be created after the research deliverable is reviewed, so its description can contain the actual findings rather than guessed context.

| Suggested task | Owner role | Required capability | Acceptance |
|---|---|---|---|
| Analyze developer audience, pains and alternatives | `research_analyst` | `research.synthesis` | Evidence-backed audience, pain points and alternatives |

Keep both tasks low risk. Ensure acceptance criteria are concrete and verifiable.

## 5. Dispatch work by verified capability

Open **调度工作台** (`/dispatch`).

For each unassigned task:

1. Generate a dispatch recommendation.
2. Inspect eligible and ineligible candidates, capability match, capacity, risk ceiling and reasons.
3. Select the intended Agent from the eligible candidates.
4. Confirm the assignment.

Expected result:

- The research task is assigned to Atlas · Research.
- The product task is assigned to Nova · Product.
- Each task moves to the ready state after dispatch confirmation.

Dispatch confirmation assigns an Agent; it does not start execution. The server rechecks eligibility and capacity at confirmation time.

If a task has a dependency, run the prerequisite task first. Do not assume a downstream Agent automatically receives another Agent's deliverable as prompt context unless that handoff is explicitly represented in the task context.

## 6. Execute the research task

Open **执行控制台** (`/execution`).

1. Find the ready research task.
2. Create an execution run.
3. If the run enters `awaiting_approval`, inspect its scope and explicitly approve or reject it.
4. Watch the run status and event timeline.
5. When it completes, inspect the deliverable and its content hash.

Review the research output before continuing. If it is incomplete, use the existing task/run correction or retry workflow rather than treating an unreviewed output as accepted.

## 7. Hand the reviewed findings to the Product Agent

After the research deliverable is reviewed:

1. Open the Company Workspace task center and create a follow-up task titled **Produce product positioning and launch brief**.
2. Set its owner role to `product_strategist`, risk to `low`, and required acceptance criteria to a concise positioning statement, target audience, differentiated value proposition, evidence and claim limitations.
3. Paste the reviewed research findings into the task description. This is the explicit handoff payload.
4. In the Dispatch Workspace, generate a recommendation and assign the task to Nova · Product after checking its verified `product.positioning` capability.
5. Create the Product Agent run from the Execution Console.
6. Review and approve it if the runtime requests approval.
7. Inspect the final launch brief and execution evidence.

This explicit handoff is intentional. The current product supports task creation, capability-based dispatch and separate Agent runs, but this demo does not claim automatic cross-Agent memory or artifact injection.

## 8. Review the complete execution record

For each run, inspect:

- Run status, attempt count and timestamps.
- Provider Turn events and token usage.
- Tool calls, approval decisions and audit events, when tools were invoked.
- Deliverable content and SHA-256 content hash.
- Cost status and any unpriced usage.
- Errors, retries or operator interventions.

The workflow is complete when both deliverables have been reviewed and the operator can trace each result to its goal, task, assigned Agent and execution run.

## What this demo proves

It demonstrates the current product loop across organization modeling, goal planning, human approval, persisted task creation, capability-aware dispatch, durable Agent execution and inspectable deliverables.

It does **not** prove:

- Autonomous Agent-to-Agent conversation or automatic shared-memory handoff.
- Autonomous skill creation, promotion or self-modification.
- Production readiness or hardened hostile-code sandbox isolation.
- Complete resource-level authorization across every API.
- Exactly-once external side effects.

These are deliberately excluded from the demo's claims.

## Troubleshooting

| Symptom | Check |
|---|---|
| Plan generation unavailable | Confirm `PLANNER_API_KEY`, `PLANNER_MODEL` and planner provider reachability |
| Agent run fails before provider response | Confirm Agent Runtime API key, provider base URL and model configuration |
| No dispatch candidate is eligible | Confirm Agent status, dispatch enabled, role match, verified capability, proficiency, risk ceiling and remaining capacity |
| Run waits for approval | Review the requested scope and make an explicit operator decision |
| Run has no cost amount | Configure token pricing or treat the usage as unpriced |
| Task cannot start | Check task status, assignment, dependency state, organization runtime pause and concurrency limits |

## Demo assets

- [OrgOS Console Preview](../assets/orgos-console-preview.svg)
- [Visual System Architecture](../architecture/orgos-visual-architecture.md)
- [Current System Status](../engineering/current-system-status.md)
