# AGENTS.md — OrgOS v2 Engineering Guidelines

## Core Axioms
1. **Zero external runtime dependencies**: `orgos/` MUST stay 100% Python >=3.10 standard library + zero-build static web assets (`orgos/web/`).
2. **Filesystem-as-Capability**: Roles (`org/roles/*.md`), Skills (`skills/*/skill.md`), Company Charter (`company.md`), and Memory (`memory/*/*.md`) are plain Markdown + YAML frontmatter files.
3. **Single-file durability**: Runtime execution state (`missions`, `tasks`, `messages`, `approvals`, `deliverables`, `audit_log`) lives in `workspace/.orgos/orgos.db` (SQLite WAL). Agents must never mutate `.orgos/orgos.db` or `.orgos/config.json` directly.
4. **Safety & reversibility**: Every mutation to `skills/`, `org/roles/`, or `company.md` creates an incremental `.bak.<n>` backup. Every `run_shell` call passes through the deterministic L0–L6 risk engine (`orgos/risk.py`).
5. **Test every boundary**: Run `python3 -m unittest discover -s tests -v` after any change.
