# OrgOS v2 — Minimal Viable Autonomous AI Company OS

> **Zero Docker. Zero Postgres. Zero Redis. Zero Build Step.**
> One command starts a self-evolving, governed, local-first AI company.

## Quick Start

```bash
python3 -m orgos
# or: ./run.sh --open-browser
```

Open **http://127.0.0.1:8787** in your browser.

- **Works out of the box**: Launches immediately in **Local Demo Mode** so you can exercise the full 6-step closed loop (dynamic role recruitment, DAG execution, L0–L6 risk approval, structured deliverables, and verified skill evolution) without setting up keys first.
- **Connect any live LLM in 5 seconds**: Open **Settings** in the bottom-left rail and enter any OpenAI-compatible `Base URL`, `API Key`, and `Model` (OpenAI, DeepSeek, OpenRouter, Ollama, vLLM, etc.).

## First-Principles Architecture

OrgOS v2 strips away multi-container enterprise bureaucracy and keeps only the irreducible **Minimum Viable Closed Loop** of an autonomous AI company:

```text
Founder Goal (with {role:} / {skill:} directives & live mid-turn steering)
      │
      ▼
1. CEO & Architect Planning
   Reads company.md + evolution memory + existing org/roles/*.md
   → Recruits new specialist role .md if needed → Outputs minimal Task DAG
      │
      ▼
2. Autonomous Specialist Execution (Parallel / Sequential DAG)
   Each turn injects refreshed external MISSION SNAPSHOT from SQLite
   Uses 6 orthogonal tools: file_actions, run_shell, memory, use_skill, skill_read, recruit_role
      │
      ▼
3. Deterministic L0–L6 Risk Governance (In-The-Loop)
   L5/L6 read-only auto-executes · L0–L4 pauses task and shows 1-click inline Approval Card
      │
      ▼
4. Structured Deliverables (./workspace/deliverables/<mission_id>/)
      │
      ▼
5. Executive Synthesis (CEO single voice to the founder)
      │
      ▼
6. Self-Evolution & Capability Growth
   Distills verified facts → ./workspace/memory/evolution/*.md (auto-injected next mission)
   Creates/patches skills → ./workspace/skills/<name>/skill.md (with .bak.<n> backup + verification gate)
```

## Workspace Layout (Human & AI Co-Editable)

Everything in your AI company lives as plain inspectable files inside `./workspace/`:

- `workspace/company.md` — Company mission, principles, and boundaries.
- `workspace/org/roles/<role_id>.md` — Declarative specialist roles (YAML frontmatter + Markdown prompt).
- `workspace/skills/<name>/skill.md` — Reusable skills loaded lazily via `use_skill` (auto `.bak.<n>` backups on mutation + verification gate).
- `workspace/memory/{company,project,evolution}/*.md` — 4-scope memory (`evolution` facts are auto-injected every turn).
- `workspace/deliverables/<mission_id>/*` — Concrete work artifacts produced by specialists.
- `workspace/.orgos/orgos.db` — Single SQLite WAL database for missions, tasks, approvals, deliverables, and audit log (protected from agent direct write).

## Run Tests

```bash
python3 -m unittest discover -s tests -v
```
