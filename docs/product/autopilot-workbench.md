# OrgOS Autopilot Workbench & End-to-End Automation

## Overview

OrgOS uses a **Goal-Level Confirmation, Task-Level Autopilot** operating model designed to minimize human clicks while preserving strict server-side governance boundaries:

1. **Zero-Friction Onboarding & Intent Entry**
   - Organizations, departments, and roles auto-generate lowercase slugs/codes when omitted.
   - `POST /api/v1/organizations/{org_id}/goals/launch` creates a `Goal` and immediately invokes the AI planner to produce a dependency-aware `PlanProposal`.
2. **One-Click Atomic Launch**
   - `POST /api/v1/organizations/{org_id}/plans/{proposal_id}/approve-and-apply` atomically verifies `expected_content_hash`, persists the `Approval` audit record, materializes all tasks and dependencies, auto-dispatches or least-privilege auto-provisions Agents for low/medium-risk work, and immediately starts root tasks.
   - `POST /api/v1/organizations/{org_id}/plans/{proposal_id}/regenerate` lets the founder adjust a pending plan in natural language.
3. **Autonomous Quality Assurance (Auto-QA) & Goal Synthesis**
   - Low/medium-risk tasks (`requires_human_review = false`) are evaluated automatically by `auto_qa_service.py` after producing a deliverable:
     - **Pass**: transitions `review -> done`, calibrates Agent capabilities with deliverable hash evidence, wakes dependent downstream tasks, and checks Goal completion.
     - **Fail**: incorporates QA revision guidance into `draft_skill_json` and reruns automatically up to `MAX_AUTO_QA_RETRIES = 2`; exceeding the limit escalates to `needs_attention` (`auto_qa_failed_max_retries`).
   - High/critical-risk tasks and tasks with `requires_human_review = true` remain gated for explicit human approval/review.
   - When all non-cancelled tasks under a Goal reach `done`, `goal_synthesis_service.py` synthesizes `Goal.final_summary_markdown` and marks the Goal `completed`. Founders can request follow-up rework via `POST /api/v1/organizations/{org_id}/goals/{goal_id}/feedback`.
4. **Background Capability Evolution Pipeline & One-Click Skill Enablement**
   - New organizations automatically bootstrap an approved default `SkillCandidatePolicy` (`v1-autopilot`).
   - `experience_worker.py` and `candidate_evaluation_worker.py` automatically chain extraction → quality assessment → declarative `SkillCandidate` creation → isolated sandbox evaluation → immutable `EvaluationReport` materialization.
   - Only candidates that **pass** sandbox evaluation appear in the Exception Inbox (`/inbox`) and AI Team (`/team?tab=skills`) for human **one-click enablement** via `POST /api/v1/organizations/{org_id}/skill-candidates/{candidate_id}/one-click-enable` (preserving final human review, package preparation, publication approval, and stable channel publication records).
5. **3+1 Converged Web Workbench & Desktop Session Handoff**
   - Navigation is converged to `/` (指挥台), `/inbox` (需我处理, inline 1-click actions), `/team` (AI 团队 & 能力成长), and `/settings` (系统与治理), with adaptive polling and legacy route compatibility.
   - `desktop/macos` `WorkspaceWebView.swift` mints a short-lived signed HS256 bearer token in native Swift from Keychain secrets and injects only the signed session token (never the signing secret) into `http://127.0.0.1:3000`.
