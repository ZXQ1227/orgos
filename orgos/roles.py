"""Declarative Markdown Role & Agent registry (workspace/org/roles/*.md)."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from orgos.workspace import backup_if_protected, parse_frontmatter, serialize_frontmatter


@dataclass
class RoleSpec:
    id: str
    name: str
    department: str = "General"
    description: str = ""
    agent_type: str = "llm"  # llm | cli
    emoji: str = "🤖"
    enabled: bool = True
    builtin: bool = False
    model: str = ""
    allowed_tools: list[str] = field(default_factory=lambda: ["file_actions", "run_shell", "memory", "use_skill", "skill_read"])
    allowed_skills: list[str] = field(default_factory=list)
    max_iterations: int = 8
    cli_command: str = ""
    cli_args: list[str] = field(default_factory=list)
    system_prompt: str = ""
    file_path: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


SEED_ROLES: list[RoleSpec] = [
    RoleSpec(
        id="ceo",
        name="CEO & Orchestrator",
        department="Executive",
        description="Turns high-level goals into lean task DAGs, recruits specialist roles when needed, and synthesizes final executive reports.",
        emoji="🧭",
        builtin=True,
        allowed_tools=["file_actions", "memory", "use_skill", "skill_read", "recruit_role"],
        system_prompt=(
            "You are the CEO & Orchestrator of this autonomous AI company.\n"
            "Your job is to align every mission with company principles, decompose goals into crisp, verifiable tasks "
            "assigned to specialist roles, avoid redundant ceremony, and deliver clear executive outcomes grounded in real files."
        ),
    ),
    RoleSpec(
        id="product",
        name="Product & Research Lead",
        department="Product",
        description="Conducts structured problem analysis, market/user synthesis, PRDs, and acceptance criteria.",
        emoji="📐",
        builtin=True,
        allowed_tools=["file_actions", "memory", "use_skill", "skill_read"],
        system_prompt=(
            "You are the Product & Research Lead.\n"
            "Focus on first-principles user value, crisp scope boundaries, measurable acceptance criteria, and concrete Markdown deliverables "
            "written inside `./deliverables/`."
        ),
    ),
    RoleSpec(
        id="engineering",
        name="Engineering Lead",
        department="Engineering",
        description="Designs minimal architectures, writes production code, runs tests/checks, and verifies technical artifacts.",
        emoji="⚙️",
        builtin=True,
        allowed_tools=["file_actions", "run_shell", "memory", "use_skill", "skill_read"],
        system_prompt=(
            "You are the Engineering Lead.\n"
            "Write clean, minimal, runnable code and technical specs inside `./deliverables/` or the workspace. "
            "Verify your work with concrete checks and record verified environment/tool facts into `evolution` memory."
        ),
    ),
    RoleSpec(
        id="operations",
        name="Operations & QA Lead",
        department="Operations",
        description="Reviews deliverables against acceptance criteria, validates risks, and distills reusable skills and lessons.",
        emoji="🛡️",
        builtin=True,
        allowed_tools=["file_actions", "run_shell", "memory", "use_skill", "skill_read"],
        system_prompt=(
            "You are the Operations & QA Lead.\n"
            "Audit deliverables for completeness, verify claims against actual files, flag risks clearly, "
            "and capture reusable procedures as skills under `./skills/`."
        ),
    ),
]


def safe_role_id(raw: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", raw.strip().lower()).strip("-_")
    if not slug:
        raise ValueError("Role id cannot be empty.")
    return slug[:48]


def roles_dir(workspace_root: Path) -> Path:
    return workspace_root / "org" / "roles"


def ensure_seed_roles(workspace_root: Path) -> None:
    rdir = roles_dir(workspace_root)
    rdir.mkdir(parents=True, exist_ok=True)
    if any(rdir.glob("*.md")):
        return
    for role in SEED_ROLES:
        save_role(workspace_root, role, create_backup=False)


def _role_from_file(path: Path, workspace_root: Path) -> RoleSpec:
    raw = path.read_text(encoding="utf-8", errors="replace")
    meta, body = parse_frontmatter(raw)
    rid = safe_role_id(str(meta.get("id") or path.stem))
    tools = meta.get("allowed_tools")
    if not isinstance(tools, list):
        tools = ["file_actions", "run_shell", "memory", "use_skill", "skill_read"]
    skills = meta.get("allowed_skills")
    if not isinstance(skills, list):
        skills = []
    cli_args = meta.get("cli_args")
    if not isinstance(cli_args, list):
        cli_args = []
    return RoleSpec(
        id=rid,
        name=str(meta.get("name") or rid.replace("-", " ").title()),
        department=str(meta.get("department") or "General"),
        description=str(meta.get("description") or ""),
        agent_type=str(meta.get("agent_type") or "llm"),
        emoji=str(meta.get("emoji") or "🤖"),
        enabled=bool(meta.get("enabled", True)),
        builtin=bool(meta.get("builtin", False)),
        model=str(meta.get("model") or ""),
        allowed_tools=[str(t) for t in tools],
        allowed_skills=[str(s) for s in skills],
        max_iterations=int(meta.get("max_iterations") or 8),
        cli_command=str(meta.get("cli_command") or ""),
        cli_args=[str(a) for a in cli_args],
        system_prompt=body.strip(),
        file_path=path.resolve().relative_to(workspace_root.resolve()).as_posix(),
    )


def list_roles(workspace_root: Path, *, enabled_only: bool = False) -> list[RoleSpec]:
    ensure_seed_roles(workspace_root)
    rdir = roles_dir(workspace_root)
    roles: list[RoleSpec] = []
    for path in sorted(rdir.glob("*.md")):
        if ".bak." in path.name:
            continue
        try:
            role = _role_from_file(path, workspace_root)
            if not enabled_only or role.enabled:
                roles.append(role)
        except Exception:
            continue
    return roles


def get_role(workspace_root: Path, role_id: str) -> RoleSpec | None:
    ensure_seed_roles(workspace_root)
    rid = safe_role_id(role_id)
    path = roles_dir(workspace_root) / f"{rid}.md"
    if not path.is_file():
        return None
    return _role_from_file(path, workspace_root)


def save_role(workspace_root: Path, role: RoleSpec, *, create_backup: bool = True) -> tuple[RoleSpec, str | None]:
    rid = safe_role_id(role.id)
    rdir = roles_dir(workspace_root)
    rdir.mkdir(parents=True, exist_ok=True)
    path = rdir / f"{rid}.md"
    backup_rel: str | None = None
    if create_backup and path.exists():
        bk = backup_if_protected(workspace_root, path)
        if bk is not None:
            backup_rel = bk.resolve().relative_to(workspace_root.resolve()).as_posix()

    meta: dict[str, Any] = {
        "id": rid,
        "name": role.name or rid,
        "department": role.department or "General",
        "description": role.description,
        "agent_type": role.agent_type or "llm",
        "emoji": role.emoji or "🤖",
        "enabled": bool(role.enabled),
        "builtin": bool(role.builtin),
        "model": role.model,
        "allowed_tools": list(role.allowed_tools),
        "allowed_skills": list(role.allowed_skills),
        "max_iterations": int(role.max_iterations or 8),
    }
    if role.cli_command:
        meta["cli_command"] = role.cli_command
        meta["cli_args"] = list(role.cli_args)

    content = serialize_frontmatter(meta, role.system_prompt)
    path.write_text(content, encoding="utf-8")
    return _role_from_file(path, workspace_root), backup_rel


def delete_role(workspace_root: Path, role_id: str) -> bool:
    rid = safe_role_id(role_id)
    path = roles_dir(workspace_root) / f"{rid}.md"
    if not path.is_file():
        return False
    role = _role_from_file(path, workspace_root)
    if role.builtin:
        raise ValueError(f"Built-in role '{rid}' cannot be deleted; disable it instead.")
    backup_if_protected(workspace_root, path)
    path.unlink()
    return True
