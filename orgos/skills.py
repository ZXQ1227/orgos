"""Markdown Skill Registry, Lazy Progressive Loader, Backup/Rollback, and Verification Gate."""

from __future__ import annotations

import re
import shutil
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from orgos.workspace import backup_if_protected, parse_frontmatter, serialize_frontmatter


@dataclass
class SkillSpec:
    name: str
    description: str
    version: int = 1
    enabled: bool = True
    verified: bool = False
    author: str = "orgos"
    allowed_commands: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    instructions: str = ""
    rel_dir: str = ""
    rel_file: str = ""
    backups: list[str] = field(default_factory=list)

    def to_summary(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "version": self.version,
            "enabled": self.enabled,
            "verified": self.verified,
            "author": self.author,
            "tags": self.tags,
            "rel_file": self.rel_file,
            "backups": self.backups,
        }

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


SEED_SKILLS: list[tuple[dict[str, Any], str]] = [
    (
        {
            "name": "structured-deliverable",
            "description": "Write clear, decision-ready Markdown deliverables with objective, evidence, recommendations, and acceptance checklist.",
            "version": 1,
            "enabled": True,
            "verified": True,
            "author": "orgos-seed",
            "tags": ["deliverable", "quality"],
        },
        """# Structured Deliverable Standard

When producing a deliverable file under `./deliverables/<mission_id>/`:
1. Start with a 3-line **Executive Summary** stating the concrete outcome.
2. Include **Key Decisions & Tradeoffs** with explicit rationale.
3. Provide **Actionable Artifacts** (tables, specs, code, or step-by-step plans) rather than abstract filler.
4. End with a **Verification Checklist** listing what was checked and any remaining open risks.
""",
    ),
    (
        {
            "name": "skill-authoring",
            "description": "Create or evolve reusable skills under ./skills/<name>/skill.md when a repeatable workflow or verified technique emerges.",
            "version": 1,
            "enabled": True,
            "verified": True,
            "author": "orgos-seed",
            "tags": ["self-evolution", "meta"],
        },
        """# Skill Authoring & Self-Evolution Guide

Create a new skill only when a workflow is genuinely reusable across future missions.
1. Choose a short kebab-case folder name: `./skills/<skill-name>/skill.md`.
2. Include valid YAML frontmatter:
   - `name`: matching the folder slug
   - `description`: one sharp sentence explaining WHEN to trigger this skill
   - `version`: integer (increment on updates)
   - `enabled`: true
   - `verified`: false (set to true after verification passes)
3. Write concise, step-by-step executable instructions with concrete pitfalls to avoid.
4. Keep each skill focused on one capability; put large templates or helper scripts in sibling files inside `./skills/<skill-name>/`.
""",
    ),
]


def safe_skill_name(raw: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", raw.strip().lower()).strip("-_")
    if not slug:
        raise ValueError("Skill name cannot be empty.")
    return slug[:64]


def skills_root(workspace_root: Path) -> Path:
    return workspace_root / "skills"


def ensure_seed_skills(workspace_root: Path) -> None:
    sroot = skills_root(workspace_root)
    sroot.mkdir(parents=True, exist_ok=True)
    if any(p.is_dir() and (p / "skill.md").is_file() for p in sroot.iterdir()):
        return
    for meta, body in SEED_SKILLS:
        save_skill(
            workspace_root,
            name=meta["name"],
            description=meta["description"],
            instructions=body,
            version=meta["version"],
            enabled=meta["enabled"],
            verified=meta["verified"],
            author=meta["author"],
            tags=meta["tags"],
            create_backup=False,
        )


def _find_skill_file(skill_dir: Path) -> Path | None:
    for candidate in ("skill.md", "SKILL.md"):
        p = skill_dir / candidate
        if p.is_file():
            return p
    return None


def _load_skill_from_dir(skill_dir: Path, workspace_root: Path) -> SkillSpec | None:
    sfile = _find_skill_file(skill_dir)
    if sfile is None:
        return None
    raw = sfile.read_text(encoding="utf-8", errors="replace")
    meta, body = parse_frontmatter(raw)
    name = safe_skill_name(str(meta.get("name") or skill_dir.name))
    desc = str(meta.get("description") or "").strip()
    if not desc:
        first_line = next((ln.strip("# ").strip() for ln in body.splitlines() if ln.strip()), name)
        desc = first_line[:140]
    allowed_cmds = meta.get("allowed_commands") if isinstance(meta.get("allowed_commands"), list) else []
    tags = meta.get("tags") if isinstance(meta.get("tags"), list) else []
    backups = sorted(p.name for p in skill_dir.glob("*.bak.*"))
    return SkillSpec(
        name=name,
        description=desc,
        version=int(meta.get("version") or 1),
        enabled=bool(meta.get("enabled", True)),
        verified=bool(meta.get("verified", False)),
        author=str(meta.get("author") or "orgos"),
        allowed_commands=[str(c) for c in allowed_cmds],
        tags=[str(t) for t in tags],
        instructions=body.strip(),
        rel_dir=skill_dir.resolve().relative_to(workspace_root.resolve()).as_posix(),
        rel_file=sfile.resolve().relative_to(workspace_root.resolve()).as_posix(),
        backups=backups,
    )


def list_skills(workspace_root: Path, *, enabled_only: bool = False) -> list[SkillSpec]:
    ensure_seed_skills(workspace_root)
    sroot = skills_root(workspace_root)
    out: list[SkillSpec] = []
    for child in sorted(sroot.iterdir()):
        if not child.is_dir() or child.name.startswith("."):
            continue
        spec = _load_skill_from_dir(child, workspace_root)
        if spec and (not enabled_only or spec.enabled):
            out.append(spec)
    return out


def get_skill(workspace_root: Path, name: str) -> SkillSpec | None:
    ensure_seed_skills(workspace_root)
    slug = safe_skill_name(name)
    sdir = skills_root(workspace_root) / slug
    if sdir.is_dir():
        return _load_skill_from_dir(sdir, workspace_root)
    # Fallback match by frontmatter name
    for spec in list_skills(workspace_root):
        if spec.name == slug:
            return spec
    return None


def save_skill(
    workspace_root: Path,
    *,
    name: str,
    description: str,
    instructions: str,
    version: int | None = None,
    enabled: bool = True,
    verified: bool = False,
    author: str = "orgos-evolution",
    allowed_commands: list[str] | None = None,
    tags: list[str] | None = None,
    create_backup: bool = True,
) -> tuple[SkillSpec, str | None]:
    slug = safe_skill_name(name)
    sdir = skills_root(workspace_root) / slug
    sdir.mkdir(parents=True, exist_ok=True)
    sfile = _find_skill_file(sdir) or (sdir / "skill.md")

    backup_rel: str | None = None
    next_version = version
    if sfile.exists():
        existing = _load_skill_from_dir(sdir, workspace_root)
        if next_version is None and existing is not None:
            next_version = existing.version + 1
        if create_backup:
            bk = backup_if_protected(workspace_root, sfile)
            if bk is not None:
                backup_rel = bk.resolve().relative_to(workspace_root.resolve()).as_posix()

    meta: dict[str, Any] = {
        "name": slug,
        "description": description.strip(),
        "version": int(next_version or 1),
        "enabled": bool(enabled),
        "verified": bool(verified),
        "author": author,
        "tags": list(tags or []),
    }
    if allowed_commands:
        meta["allowed_commands"] = list(allowed_commands)

    sfile.write_text(serialize_frontmatter(meta, instructions), encoding="utf-8")
    loaded = _load_skill_from_dir(sdir, workspace_root)
    assert loaded is not None
    return loaded, backup_rel


def verify_skill(workspace_root: Path, name: str) -> dict[str, Any]:
    """Run deterministic structural & quality verification before marking a skill verified=true."""
    spec = get_skill(workspace_root, name)
    if spec is None:
        return {"ok": False, "errors": [f"Skill '{name}' not found."]}

    errors: list[str] = []
    if len(spec.description.strip()) < 10:
        errors.append("Skill description must be at least 10 characters explaining when to trigger it.")
    if len(spec.instructions.strip()) < 40:
        errors.append("Skill instructions are too short (<40 chars) to be actionable.")
    if not re.search(r"(^|\n)(#|\d+\.|- )", spec.instructions):
        errors.append("Skill instructions should include structured headings or concrete steps.")

    if errors:
        return {"ok": False, "skill": spec.name, "errors": errors}

    updated, _ = save_skill(
        workspace_root,
        name=spec.name,
        description=spec.description,
        instructions=spec.instructions,
        version=spec.version,
        enabled=spec.enabled,
        verified=True,
        author=spec.author,
        allowed_commands=spec.allowed_commands,
        tags=spec.tags,
        create_backup=False,
    )
    return {"ok": True, "skill": updated.to_dict(), "errors": []}


def rollback_skill(workspace_root: Path, name: str, backup_filename: str) -> SkillSpec:
    slug = safe_skill_name(name)
    sdir = skills_root(workspace_root) / slug
    sfile = _find_skill_file(sdir) or (sdir / "skill.md")
    backup_path = (sdir / backup_filename).resolve()
    if backup_path.parent != sdir.resolve() or not backup_path.is_file() or ".bak." not in backup_path.name:
        raise ValueError(f"Invalid backup file '{backup_filename}' for skill '{slug}'.")
    backup_if_protected(workspace_root, sfile)
    shutil.copy2(backup_path, sfile)
    loaded = _load_skill_from_dir(sdir, workspace_root)
    assert loaded is not None
    return loaded


def delete_skill(workspace_root: Path, name: str) -> bool:
    slug = safe_skill_name(name)
    sdir = skills_root(workspace_root) / slug
    if not sdir.is_dir():
        return False
    shutil.rmtree(sdir)
    return True


def read_skill_resource(workspace_root: Path, skill_name: str, action: str = "list", rel_path: str = ".") -> str:
    """Safely read/list supplementary files jailed strictly inside a skill's own directory."""
    spec = get_skill(workspace_root, skill_name)
    if spec is None:
        return f"Error: Skill '{skill_name}' not found."
    sdir = (workspace_root / spec.rel_dir).resolve()
    target = (sdir / (rel_path or ".")).resolve()
    try:
        target.relative_to(sdir)
    except ValueError:
        return f"Error: Path '{rel_path}' escapes skill directory '{spec.name}'."

    if action == "list":
        if not target.is_dir():
            return f"Error: '{rel_path}' is not a directory."
        entries = sorted(p.relative_to(sdir).as_posix() for p in target.rglob("*") if ".bak." not in p.name)
        return "\n".join(entries) if entries else "(empty skill directory)"
    if action == "read":
        if not target.is_file():
            return f"Error: '{rel_path}' is not a file."
        return target.read_text(encoding="utf-8", errors="replace")[:16000]
    return f"Error: Unsupported skill_read action '{action}' (expected 'list' or 'read')."


def render_skill_index(workspace_root: Path, allowed_skills: list[str] | None = None) -> str:
    """Progressive disclosure: expose ONLY skill names and descriptions until `use_skill` is called."""
    skills = list_skills(workspace_root, enabled_only=True)
    if allowed_skills:
        allowed_set = set(allowed_skills)
        skills = [s for s in skills if s.name in allowed_set]
    if not skills:
        return "(no active skills)"
    lines = []
    for s in skills:
        badge = "verified" if s.verified else "draft"
        lines.append(f"- {s.name} [v{s.version}, {badge}]: {s.description}")
    return "\n".join(lines)
