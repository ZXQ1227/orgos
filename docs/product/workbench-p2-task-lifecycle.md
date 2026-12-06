# OrgOS Workbench P2 — Task Lifecycle Workspace

## Objective

Turn the existing task, dispatch, and execution surfaces into one coherent operator workflow. The Task Workspace is the lifecycle entry point; the existing Dispatch Workspace remains authoritative for candidate evaluation and assignment, and the Execution Console remains authoritative for run approvals, runtime controls, tool activity, recovery, and deliverables.

## Existing capabilities retained

- `/`: company command center and basic task management.
- `/dispatch`: Agent capability registry, deterministic candidate generation, human dispatch confirmation, and dispatch overview.
- `/execution`: durable Agent Runs, approvals, cancellation/retry, run events, tool-call audit, deliverables, runtime policy, and usage.
- `/planning`: goal-to-plan generation, content-hash-bound human approval, and task creation.

P2 must not fork or duplicate those domain operations in a second frontend or weaken their server-side authorization.

## P2.1 — Unified Task Workspace (this delivery slice)

Route: `/tasks`.

- Organization-scoped task list with status filters and search.
- Lifecycle summary counts for total, unassigned, running, and awaiting-review tasks.
- Task detail with owner Agent, owner Role, risk level, task-level capability requirements, acceptance criteria, and latest known execution reference.
- Contextual hand-off to Dispatch for backlog tasks and Execution Console for ready/running/failed tasks.
- Human acceptance actions for review tasks and re-queue action for blocked tasks, using the existing task transition API.
- Organization switching clears stale task data; request sequencing prevents late responses from a previous organization overwriting the current view.
- Add a first-class Workbench navigation entry without removing the existing home-page task tab.

## P2.2 — Cross-surface hand-off

- Preserve selected organization and task identity when navigating between Task Workspace, Dispatch, and Execution.
- Dispatch should open the requested task and its candidate proposal context when available.
- Execution should open the latest run for the requested task, or clearly guide the operator to create one when no run exists.
- Return navigation should preserve the operator's previous filter and selected task.

## P2.2 delivery status

- [x] Task Workspace hand-off carries organization ID, task ID, and a return URL containing the prior status filter, search query, and selected task.
- [x] Dispatch reads the requested organization/task, opens the task tab, highlights the target task, restores the latest saved candidate snapshot through an organization-scoped read endpoint, and provides a return link. New recommendation generation and human confirmation remain explicit operator actions.
- [x] Execution reads the requested organization/task, selects the most recent matching run, and opens the run inspector.
- [x] When no run exists, Execution displays task context and only exposes Create Execution when the task is `ready` and has an assigned Agent; existing server-side approval and runtime policy remain authoritative.
- [x] Return links restore the Task Workspace URL state.
- [ ] Browser-level acceptance across all three surfaces and organization switching.

## P2.3 — Lifecycle consistency and evidence

### Authoritative task status matrix

| Current state | Allowed next states | Preconditions / authority |
|---|---|---|
| `backlog` | `ready`, `cancelled` | Dispatch confirmation assigns an accountable Agent; cancellation is an explicit task transition |
| `ready` | `running`, `cancelled` | Runtime claims the run to start execution; cancellation is an explicit transition |
| `running` | `blocked`, `review`, `failed`, `cancelled` | Runtime completion/failure/cancellation or authorized blocker action |
| `blocked` | `ready`, `failed`, `cancelled` | Operator resolves blocker and re-queues, or applies terminal resolution |
| `review` | `done`, `ready`, `failed` | Human acceptance, return for rework, or explicit failure resolution |
| `failed` | `ready`, `cancelled` | Operator chooses retry/re-queue or cancellation |
| `done`, `cancelled` | none | Terminal states; create a new task for further work |

- `packages/domain/orgos_domain/tasks.py` remains the canonical transition graph.
- Transition requests may include `expected_status`; stale writes return HTTP 409. The API locks the task row before validation and persistence.
- Runtime remains authoritative for `ready → running` and execution completion/failure; dispatch confirmation remains authoritative for assignment and proposal decisions. Capability fit does not grant tool permissions.
- An organization-scoped task timeline joins task audit events, dispatch proposals, AgentRuns, run events, ToolCalls, Recovery Episodes/events, and deliverable hashes. Raw tool inputs/outputs, provider messages, and arbitrary event payloads are intentionally excluded.

### P2.3 delivery status

- [x] Add expected-status optimistic concurrency to task transitions.
- [x] Add exhaustive domain transition-matrix tests and API tests for illegal, terminal, and stale transitions.
- [x] Add organization-scoped timeline evidence for Audit, Dispatch, AgentRun, run events, ToolCalls, Recovery Episodes/events, and Deliverables.
- [x] Add bounded page size (1–100), offset pagination, stable descending ordering, and per-source query limits.
- [x] Add integration coverage for Run, ToolCall, Recovery, Deliverable evidence, pagination, ordering, and sensitive-payload non-disclosure.
- [ ] Browser-level acceptance of timeline filtering, load-more behavior, and status-conflict feedback.

- Prefer deterministic API/integration tests before introducing browser automation dependencies.

## P2.4 — Operational governance

- Bring pending approvals, blocked tasks, failed runs, recovery-required episodes, and unpriced usage into a consistent attention queue.
- Add traceable links between Task, Dispatch Proposal, AgentRun, ToolCall, Recovery Episode, and Deliverable.
- Keep all authorization, risk, approval, capacity, budget, and recovery decisions on the server.

## Explicit boundaries

- Role capability requirements remain distinct from Agent capability records and Task-level required capabilities.
- A Role-Agent fit assessment is advisory; it does not grant tool permissions or authorize execution.
- Dispatch confirmation assigns a task but does not start execution.
- Task Workspace acceptance does not bypass run approval, recovery authorization, or evidence checks.
- No new identity, permission, or runtime authority is created by a frontend navigation action.

## P2.1 acceptance

- [ ] `/tasks` is available from the global Workbench navigation.
- [ ] Task list, filters, search, summary counts, and detail load from organization-scoped APIs.
- [ ] Task detail shows assignment, risk, task capability requirements, acceptance criteria, and latest run reference.
- [ ] Backlog tasks link to Dispatch; ready/running/failed tasks link to Execution.
- [ ] Review tasks can be accepted or returned through the existing transition endpoint.
- [ ] Blocked tasks can be re-queued through the existing transition endpoint.
- [ ] Organization switching does not show stale data from the previous organization.
- [ ] Web build and full repository CI pass.
- [ ] Manual browser acceptance covers desktop and narrow viewport layouts.

## Delivery status

- P2.1 implementation is in PR #38 on `workbench/p2-task-lifecycle`; CI passed, PR remains Draft and unmerged.
- P2.2 implementation is in progress on `workbench/p2-cross-surface-context`; code-level hand-off behavior is implemented, while browser-level acceptance remains open.
- P2.3 implementation is in PR #40 on `workbench/p2-lifecycle-consistency-evidence`; status transition guards, evidence aggregation, pagination, and integration tests are implemented in the current draft. CI and browser acceptance remain open.
- P2.4 remains planned and must not be described as implemented until its acceptance gates pass.


### Timeline API contract

- `GET /organizations/{organization_id}/tasks/{task_id}/timeline?limit=50&offset=0`
- Response shape: `{ items, limit, offset, has_more }`; maximum page size is 100 and offset is bounded.
- Each source query joins through the task's organization-scoped AgentRun/ToolCall/Recovery relationships, is ordered by its own event timestamp and stable ID tie-breaker, and is bounded to the requested window before the merged page is sorted. Related IDs are not loaded into unbounded `IN` clauses.
- The merged timeline is newest-first, ordered by `occurred_at DESC, type DESC, id DESC`; the UI keeps this order and appends older pages.
- The response exposes controlled metadata only: status, actor reference, tool code, structured error code, retry/recovery counters, deliverable title, and hashes. It never returns raw tool input/result, recovery payload, deliverable body, provider messages, or arbitrary event payloads.
- The UI supports event-type filtering and explicit load-more; changing task or organization resets the page state.
