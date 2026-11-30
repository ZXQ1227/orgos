# Phase 1.2 · Company Console

## Goal
Turn the Phase 1 organization and work APIs into an operable company console. This phase is a human-operated management surface, not autonomous execution.

## Delivered surface
- Company onboarding and company switching.
- Overview metrics for goals, tasks, completion, and organization size.
- Department and Role creation.
- Agent instance registration against an existing Role.
- Goal creation with success metrics and optional due date.
- Task creation with optional Goal, Role/Agent owner, acceptance criteria, and a recorded budget ceiling.
- Task status transitions through the existing domain state machine.
- Responsive desktop/mobile layout.
- Next.js same-origin API proxy to FastAPI to avoid browser CORS configuration.

## Important boundaries
- Authentication and tenant authorization are not implemented. Run locally or behind a trusted development boundary only.
- Agent registration stores metadata only; it does not call a model or execute tools.
- Task budget_limit is stored metadata only. It is not a spending authorization or enforcement mechanism.
- Goal success metrics are descriptive metadata; no automated KPI evaluator exists.
- Task dependencies are supported by the API but are not yet visually managed in this console.

## Local development
1. Start the API and infrastructure from repository root with `docker compose up --build postgres api`.
2. Run the web app from `apps/web`: `npm install && npm run dev`.
3. Copy `.env.example` to `.env.local` if the API is not at the default URL.
4. Open `http://localhost:3000`.

## Next
- Authentication and organization membership / authorization.
- Visual task dependency editor and task hierarchy.
- Goal-to-task planning proposal with human approval before persistence.
- Agent execution gateway with server-enforced risk and budget policies.
