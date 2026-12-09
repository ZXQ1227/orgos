"""Workspace filesystem layout, path jail, versioned backups, frontmatter & content patching."""

from __future__ import annotations

import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any


PROTECTED_DB_REL = ".orgos/orgos.db"
BACKUP_PREFIXES = ("skills/", "org/roles/", "company.md")


DEFAULT_COMPANY_MD = """---
name: OrgOS Studio
mission: Operate as an autonomous, self-evolving AI company that turns high-level goals into verified deliverables.
---

# Company Charter

## Operating Principles
1. Deliver concrete, verifiable files inside `./deliverables/` rather than empty prose.
2. Reuse verified facts from `evolution` memory before rediscovering environment or tool behavior.
3. Keep roles, skills, and memory as clean, human-readable Markdown so both founders and agents can evolve them together.
4. Pause for human approval before high-risk (L0-L4) shell or external actions.
"""


def ensure_workspace_layout(workspace_root: Path) -> Path:
    """Create the canonical single-root company workspace layout."""
    root = workspace_root.resolve()
    for rel in (
        ".orgos",
        "org/roles",
        "skills",
        "memory/company",
        "memory/project",
        "memory/evolution",
        "deliverables",
    ):
        (root / rel).mkdir(parents=True, exist_ok=True)

    company_file = root / "company.md"
    if not company_file.exists():
        company_file.write_text(DEFAULT_COMPANY_MD, encoding="utf-8")
    return root


def resolve_safe_path(workspace_root: Path, raw_path: str, *, allow_root: bool = False) -> Path:
    """Resolve a workspace-relative (or contained absolute) path strictly inside workspace_root."""
    root = workspace_root.resolve()
    cleaned = (raw_path or ".").strip()
    if not cleaned:
        cleaned = "."

    candidate = Path(cleaned)
    if candidate.is_absolute():
        resolved = candidate.resolve()
    else:
        resolved = (root / cleaned).resolve()

    if resolved == root:
        if allow_root:
            return resolved
        raise ValueError("Workspace root itself cannot be modified or deleted; target a file or subdirectory.")

    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise ValueError(f"Path '{raw_path}' escapes the workspace root ({root}).") from exc

    return resolved


def ensure_mutation_allowed(workspace_root: Path, target: Path, *, self_evolution_mode: bool = True) -> None:
    """Enforce workspace protection boundaries (protect SQLite DB; gate skills mutation by self-evolution mode)."""
    root = workspace_root.resolve()
    rel = target.resolve().relative_to(root).as_posix()

    if rel == ".orgos" or rel.startswith(".orgos/"):
        if rel == PROTECTED_DB_REL or rel.startswith(PROTECTED_DB_REL + "-") or rel == ".orgos/config.json":
            raise ValueError(
                f"Protected runtime state '{rel}' is managed by OrgOS and cannot be mutated directly."
            )

    if rel == "skills":
        raise ValueError("The skills root directory itself cannot be modified or deleted; target a skill folder.")

    if rel.startswith("skills/") and not self_evolution_mode:
        raise ValueError("Skill mutation is disabled because self_evolution_mode is off.")


def backup_if_protected(workspace_root: Path, target: Path) -> Path | None:
    """Create an incremental .bak.<n> backup before mutating self-evolution assets (skills, roles, company.md)."""
    if not target.exists() or not target.is_file():
        return None
    root = workspace_root.resolve()
    rel = target.resolve().relative_to(root).as_posix()
    if not any(rel == prefix or rel.startswith(prefix) for prefix in BACKUP_PREFIXES):
        return None
    if ".bak." in target.name:
        return None

    idx = 1
    while True:
        backup = target.with_name(f"{target.name}.bak.{idx}")
        if not backup.exists():
            shutil.copy2(target, backup)
            return backup
        idx += 1


# ---------------------------------------------------------------------------
# Zero-dependency YAML Frontmatter Parser & Serializer (for skill.md / roles)
# ---------------------------------------------------------------------------

def _parse_scalar(raw: str) -> Any:
    val = raw.strip()
    if not val:
        return ""
    if (val.startswith('"') and val.endswith('"')) or (val.startswith("'") and val.endswith("'")):
        return val[1:-1]
    low = val.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    if low in ("null", "none", "~"):
        return None
    if re.fullmatch(r"-?\d+", val):
        return int(val)
    if val.startswith("[") and val.endswith("]"):
        inner = val[1:-1].strip()
        if not inner:
            return []
        return [_parse_scalar(part) for part in inner.split(",") if part.strip()]
    return val


def parse_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    """Parse `---\\nkey: val\\n---\\nbody` markdown documents without external YAML deps."""
    normalized = text.replace("\r\n", "\n")
    if not normalized.startswith("---\n"):
        return {}, normalized

    end_idx = normalized.find("\n---", 4)
    if end_idx == -1:
        return {}, normalized

    header_block = normalized[4:end_idx]
    body_start = end_idx + 4
    if body_start < len(normalized) and normalized[body_start] == "\n":
        body_start += 1
    body = normalized[body_start:].lstrip("\n")

    meta: dict[str, Any] = {}
    current_list_key: str | None = None

    for line in header_block.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if re.match(r"^\s*-\s+", line) and current_list_key is not None:
            item_raw = re.sub(r"^\s*-\s+", "", line, count=1)
            meta.setdefault(current_list_key, []).append(_parse_scalar(item_raw))
            continue
        if ":" in line:
            key, rest = line.split(":", 1)
            key = key.strip()
            rest_stripped = rest.strip()
            if not rest_stripped:
                meta[key] = []
                current_list_key = key
            else:
                meta[key] = _parse_scalar(rest_stripped)
                current_list_key = None

    return meta, body


def _format_scalar(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "null"
    if isinstance(value, (int, float)):
        return str(value)
    text = str(value)
    if any(ch in text for ch in (":", "#", "[", "]", "{", "}", "\n")) or text.strip() != text:
        escaped = text.replace('"', '\\"')
        return f'"{escaped}"'
    return text


def serialize_frontmatter(meta: dict[str, Any], body: str) -> str:
    lines = ["---"]
    for key, val in meta.items():
        if isinstance(val, list):
            if not val:
                lines.append(f"{key}: []")
            else:
                lines.append(f"{key}:")
                for item in val:
                    lines.append(f"  - {_format_scalar(item)}")
        else:
            lines.append(f"{key}: {_format_scalar(val)}")
    lines.append("---")
    body_clean = body.strip("\n")
    return "\n".join(lines) + ("\n\n" + body_clean + "\n" if body_clean else "\n")


# ---------------------------------------------------------------------------
# Content-Based Unified Diff Patcher (inspired by Rabbit Chat Studio patch.rs)
# ---------------------------------------------------------------------------

@dataclass
class _Hunk:
    old_start_hint: int
    lines: list[tuple[str, str]]  # (' ' | '-' | '+', text)


def _parse_hunks(patch_text: str) -> list[_Hunk]:
    hunks: list[_Hunk] = []
    current: _Hunk | None = None
    for raw_line in patch_text.replace("\r\n", "\n").splitlines():
        if raw_line.startswith(("diff --git ", "--- ", "+++ ")):
            continue
        if raw_line.startswith("@@"):
            m = re.search(r"-(\d+)", raw_line)
            hint = int(m.group(1)) if m else 1
            current = _Hunk(old_start_hint=max(0, hint - 1), lines=[])
            hunks.append(current)
            continue
        if current is None:
            continue
        if raw_line.startswith("\\ No newline"):
            continue
        if raw_line.startswith((" ", "-", "+")):
            current.lines.append((raw_line[0], raw_line[1:]))
        elif raw_line == "":
            current.lines.append((" ", ""))
    if not hunks:
        raise ValueError(
            "Patch contains no '@@' hunk header. Expected unified diff format with @@ ... @@ hunks."
        )
    return hunks


def apply_unified_patch(original_text: str, patch_text: str) -> tuple[str, list[str]]:
    """Apply a unified diff located by content rather than rigid line numbers."""
    eol = "\r\n" if "\r\n" in original_text else "\n"
    trailing_nl = original_text.endswith(("\n", "\r\n"))
    lines = original_text.replace("\r\n", "\n").splitlines()
    hunks = _parse_hunks(patch_text)
    notes: list[str] = []

    offset = 0
    for idx, hunk in enumerate(hunks, start=1):
        old_seq = [text for kind, text in hunk.lines if kind in (" ", "-")]
        new_seq = [text for kind, text in hunk.lines if kind in (" ", "+")]

        if not old_seq:
            insert_at = min(len(lines), max(0, hunk.old_start_hint + offset))
            lines[insert_at:insert_at] = new_seq
            offset += len(new_seq)
            notes.append(f"Hunk #{idx}: inserted {len(new_seq)} line(s) at line {insert_at + 1}.")
            continue

        # Search exact match first, then trailing-whitespace-insensitive
        matches = [
            pos
            for pos in range(0, len(lines) - len(old_seq) + 1)
            if lines[pos : pos + len(old_seq)] == old_seq
        ]
        match_mode = "exact"
        if not matches:
            old_r = [s.rstrip() for s in old_seq]
            matches = [
                pos
                for pos in range(0, len(lines) - len(old_seq) + 1)
                if [s.rstrip() for s in lines[pos : pos + len(old_seq)]] == old_r
            ]
            match_mode = "trailing-whitespace-insensitive"

        if not matches:
            # Check if result is already applied
            if any(
                lines[pos : pos + len(new_seq)] == new_seq
                for pos in range(0, len(lines) - len(new_seq) + 1)
            ):
                notes.append(f"Hunk #{idx}: target content already present; skipped.")
                continue
            preview = "\n".join(old_seq[:6])
            raise ValueError(
                f"Hunk #{idx} could not be located in file. Re-read the file and copy context lines verbatim.\n"
                f"Expected lines:\n{preview}"
            )

        hint_pos = max(0, hunk.old_start_hint + offset)
        chosen = min(matches, key=lambda p: abs(p - hint_pos))
        if len(matches) > 1:
            notes.append(
                f"Hunk #{idx}: multiple matches ({len(matches)}); selected closest to hint at line {chosen + 1}."
            )
        lines[chosen : chosen + len(old_seq)] = new_seq
        offset += len(new_seq) - len(old_seq)
        if match_mode != "exact":
            notes.append(f"Hunk #{idx}: applied using {match_mode} matching.")

    result = eol.join(lines)
    if trailing_nl and not result.endswith(eol):
        result += eol
    return result, notes
