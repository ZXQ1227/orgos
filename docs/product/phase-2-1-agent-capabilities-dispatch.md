# Phase 2.1 · Agent capability model and explainable task dispatch

## Product boundary
Phase 2.1 selects and assigns an Agent to an approved backlog task. It does not execute the task, invoke tools, start a run, or grant new authority.

## Capability registry
An Agent capability is a structured, organization-scoped record:
- `code`: stable machine-readable skill key (e.g. `research.synthesis`, `python.data_analysis`)
- `proficiency`: 1-5 self/owner assessed level
- `verified`: evidence reviewed by a human; unverified skills never satisfy dispatch requirements
- `status`: active/inactive
- `evidence`: short reference to an evaluation, deliverable, or benchmark (not a credential)

Agent instance additionally declares `max_concurrency` and `dispatch_enabled`. Role remains a distinct authority/responsibility boundary. Capability does not imply permission.

Tasks declare `risk_level` and `required_capabilities` as [{code, min_proficiency}]. Existing plan role assignment is a hard role constraint when present.

## Dispatch policy: capability-fit-v1
Hard filters, in order:
1. Same organization and dispatch enabled.
2. Agent status is configured or active.
3. Explicit task role must match the Agent role.
4. Role risk ceiling must cover task risk.
5. Agent has every required capability, active, verified and at/above minimum proficiency.
6. Current assigned workload is below max_concurrency.

Eligible candidates are ranked deterministically:
- 80% capability proficiency: mean(proficiency / 5) across required capabilities (1.0 when no explicit skill requirements).
- 20% capacity headroom: (max_concurrency - active_load) / max_concurrency.
- Stable tie-break by Agent UUID.
No LLM participates in eligibility or ranking. Scores and exclusion reasons are persisted as a candidate snapshot.

## Human confirmation
A recommendation creates an immutable candidate snapshot and a pending proposal. Human confirmation must choose a candidate from that snapshot. Choosing a non-top eligible candidate requires a reason. The server rechecks current eligibility and capacity at confirmation time; stale proposals cannot be forced through. Assignment sets task owner and moves it to ready. It does not start execution.

## Concurrency and limits
Capacity counts tasks assigned in backlog, ready, running, review and blocked states. This is intentionally conservative. The confirmation path locks the proposal and task rows; capacity is rechecked before assigning. Production-grade concurrent reservation requires a future atomic capacity reservation/lease table or serializable locking per Agent; row locks on proposal/task alone cannot completely prevent two different tasks consuming the final slot concurrently. Phase 2.1 therefore remains a local/single-operator dispatch MVP and must not be marketed as race-proof distributed scheduling.

## Security / governance
- Capability registration is not self-attestation of trusted competence. Only `verified=true` records are dispatchable. Verification is a separate audited human action; the current `human:local-dev` actor is a placeholder, not an authenticated identity. Do not expose this API publicly until authentication/RBAC is implemented.
- Role risk ceiling is a hard ceiling, not a score.
- Dispatch never changes role authority or tool permissions.
- No agent may edit its own capabilities, risk ceiling or dispatch switch through runtime.
- Manual override cannot bypass hard eligibility checks.

## API
- `POST /api/v1/organizations/{org}/agents/{agent}/capabilities`
- `GET /api/v1/organizations/{org}/agents/{agent}/capabilities`
- `POST /api/v1/organizations/{org}/agents/{agent}/capabilities/{capability}/verification` body: `{verified, reason}`
- `POST /api/v1/organizations/{org}/agents/{agent}/capabilities/{capability}/verification` body: `{verified, reason}`
- `POST /api/v1/organizations/{org}/dispatch/recommendations` body: `{task_id}`
- `POST /api/v1/organizations/{org}/dispatch/recommendations/{proposal}/confirm` body: `{agent_id, reason?}`

## Non-goals
No task execution, run lifecycle, tool invocation, token budget metering, auto-reassignment, learning-to-rank, or automatic capability verification.
