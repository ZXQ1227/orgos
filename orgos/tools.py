"""6 Orthogonal High-Leverage Tools with Workspace Jail, Content Patch, Risk Gate & Self-Growth."""

from __future__ import annotations

import difflib
import fnmatch
import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from orgos.config import OrgOSConfig
from orgos.db import OrgOSDB
from orgos.memory import MemoryStore
from orgos.risk import RiskReport, assess_shell_risk
from orgos.roles import RoleSpec, save_role
from orgos.skills import get_skill, read_skill_resource
from orgos.workspace import (
    apply_unified_patch,
    backup_if_protected,
    ensure_mutation_allowed,
    resolve_safe_path,
)

ApprovalHandler = Callable[[str, str, str, RiskReport], tuple[bool, str]]


@dataclass
class ToolContext:
    workspace_root: Path
    config: OrgOSConfig
    db: OrgOSDB
    memory: MemoryStore
    mission_id: str
    task_id: str
    actor: str
    approval_handler: ApprovalHandler | None = None
    loaded_skills: set[str] = field(default_factory=set)
    mission_accomplished: bool = False
    final_report: str = ""
    on_event: Callable[[str, dict[str, Any]], None] | None = None


def get_tool_schemas(allowed_tools: list[str], *, include_mission_tools: bool = True) -> list[dict[str, Any]]:
    """Return OpenAI-compatible function tool definitions filtered to allowed_tools."""
    catalog: dict[str, dict[str, Any]] = {
        "file_actions": {
            "type": "function",
            "function": {
                "name": "file_actions",
                "description": (
                    "Perform file operations strictly inside the company workspace (./deliverables, ./skills, ./org/roles, etc.). "
                    "Supports read, write, patch (content-located unified diff), list, search, mkdir, diff, move, delete. "
                    "Mutations under ./skills/ and ./org/roles/ automatically create .bak.<n> backups; .orgos/orgos.db is protected."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "action": {
                            "type": "string",
                            "enum": ["read", "write", "patch", "list", "search", "mkdir", "diff", "move", "delete"],
                        },
                        "path": {"type": "string", "description": "Workspace-relative path such as ./deliverables/plan.md or ."},
                        "content": {"type": "string", "description": "File content for 'write'."},
                        "patch": {"type": "string", "description": "Unified diff with @@ hunks for 'patch'."},
                        "new_path": {"type": "string", "description": "Destination path for 'move' or second file for 'diff'."},
                        "query": {"type": "string", "description": "Search text/regex for 'search'."},
                        "glob": {"type": "string", "description": "Optional filename glob filter for 'search', e.g. '*.md'."},
                        "start_line": {"type": "integer", "description": "1-based start line for 'read'."},
                        "end_line": {"type": "integer", "description": "1-based end line for 'read'."},
                    },
                    "required": ["action", "path"],
                },
            },
        },
        "run_shell": {
            "type": "function",
            "function": {
                "name": "run_shell",
                "description": (
                    "Execute a shell command inside the workspace root with deterministic L0-L6 risk assessment. "
                    "L5/L6 read-only commands execute directly; L0-L4 commands pause for inline human confirmation."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "command": {"type": "string", "description": "Shell command to run in workspace root."},
                        "timeout_seconds": {"type": "integer", "description": "Timeout in seconds (default 30, max 120)."},
                    },
                    "required": ["command"],
                },
            },
        },
        "memory": {
            "type": "function",
            "function": {
                "name": "memory",
                "description": (
                    "Persist and retrieve company knowledge across scopes: 'session', 'project', 'company', 'evolution' "
                    "(verified cross-session operational facts auto-injected on future missions), and read-only 'all'."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "action": {"type": "string", "enum": ["add", "get", "list", "search", "delete"]},
                        "scope": {"type": "string", "enum": ["session", "project", "company", "evolution", "all"]},
                        "key": {"type": "string", "description": "Short slug key for add/get/delete."},
                        "content": {"type": "string", "description": "Markdown content for add."},
                        "query": {"type": "string", "description": "Search query for search."},
                        "tags": {"type": "array", "items": {"type": "string"}},
                    },
                    "required": ["action"],
                },
            },
        },
        "use_skill": {
            "type": "function",
            "function": {
                "name": "use_skill",
                "description": "Load full instructions for a named skill on demand. Only load skills when clearly needed.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "skill_name": {"type": "string", "description": "Name of the skill to load."},
                    },
                    "required": ["skill_name"],
                },
            },
        },
        "skill_read": {
            "type": "function",
            "function": {
                "name": "skill_read",
                "description": "List or read supplementary files strictly inside an active skill's folder.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "skill_name": {"type": "string"},
                        "action": {"type": "string", "enum": ["list", "read"]},
                        "path": {"type": "string", "description": "Path relative to skill directory (default '.')."},
                    },
                    "required": ["skill_name", "action"],
                },
            },
        },
        "recruit_role": {
            "type": "function",
            "function": {
                "name": "recruit_role",
                "description": (
                    "Capability self-building: create or update a specialist role definition under ./org/roles/<id>.md "
                    "so the company gains a persistent new specialist."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string", "description": "Kebab-case role id, e.g. 'growth-analyst'."},
                        "name": {"type": "string", "description": "Human-readable role title."},
                        "department": {"type": "string", "description": "Department name."},
                        "description": {"type": "string", "description": "Concise summary of responsibilities."},
                        "system_prompt": {"type": "string", "description": "Detailed operating instructions for this role."},
                        "allowed_tools": {"type": "array", "items": {"type": "string"}},
                        "emoji": {"type": "string"},
                    },
                    "required": ["id", "name", "description", "system_prompt"],
                },
            },
        },
    }

    mission_tools: list[dict[str, Any]] = [
        {
            "type": "function",
            "function": {
                "name": "mission_tasks",
                "description": (
                    "Manage externalized mission task state in SQLite (list, add, update_status, mark_accomplished). "
                    "Use this instead of relying on chat history to track sub-steps."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "action": {
                            "type": "string",
                            "enum": ["list", "add", "update_status", "mark_accomplished"],
                        },
                        "task_id": {"type": "string"},
                        "title": {"type": "string"},
                        "description": {"type": "string"},
                        "status": {"type": "string", "enum": ["pending", "in_progress", "completed", "failed"]},
                        "final_report": {"type": "string"},
                    },
                    "required": ["action"],
                },
            },
        }
    ]

    result = [catalog[name] for name in allowed_tools if name in catalog]
    if include_mission_tools:
        result.extend(mission_tools)
    return result


def _handle_file_actions(ctx: ToolContext, args: dict[str, Any]) -> str:
    action = str(args.get("action") or "").strip().lower()
    raw_path = str(args.get("path") or ".")

    if action in ("list", "search"):
        target = resolve_safe_path(ctx.workspace_root, raw_path, allow_root=True)
    elif action in ("read", "diff"):
        target = resolve_safe_path(ctx.workspace_root, raw_path, allow_root=False)
    else:
        target = resolve_safe_path(ctx.workspace_root, raw_path, allow_root=False)
        ensure_mutation_allowed(
            ctx.workspace_root, target, self_evolution_mode=ctx.config.self_evolution_mode
        )

    rel = target.resolve().relative_to(ctx.workspace_root.resolve()).as_posix()

    if action == "read":
        if not target.is_file():
            return f"Error: '{rel}' does not exist or is not a file."
        lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
        start = max(1, int(args.get("start_line") or 1))
        end = int(args.get("end_line") or len(lines))
        if end < start:
            return "Error: end_line must be >= start_line."
        selected = lines[start - 1 : end]
        body = "\n".join(f"{idx}: {ln}" for idx, ln in enumerate(selected, start=start))
        return f"[{rel} lines {start}-{min(end, len(lines))} of {len(lines)}]\n{body[:18000]}"

    if action == "write":
        content = str(args.get("content") or "")
        target.parent.mkdir(parents=True, exist_ok=True)
        bk = backup_if_protected(ctx.workspace_root, target)
        target.write_text(content, encoding="utf-8")
        if rel.startswith("deliverables/"):
            first_line = next((ln.strip("# ").strip() for ln in content.splitlines() if ln.strip()), rel)
            ctx.db.record_deliverable(
                ctx.mission_id, rel, task_id=ctx.task_id, role_id=ctx.actor, summary=first_line[:160]
            )
        bk_note = f" (backup: {bk.name})" if bk else ""
        return f"Wrote {len(content)} chars to ./{rel}{bk_note}."

    if action == "patch":
        if not target.is_file():
            return f"Error: Cannot patch '{rel}' because it does not exist."
        patch_text = str(args.get("patch") or "")
        orig = target.read_text(encoding="utf-8", errors="replace")
        patched, notes = apply_unified_patch(orig, patch_text)
        bk = backup_if_protected(ctx.workspace_root, target)
        target.write_text(patched, encoding="utf-8")
        bk_note = f" (backup: {bk.name})" if bk else ""
        note_str = ("\nNotes: " + "; ".join(notes)) if notes else ""
        return f"Patched ./{rel}{bk_note}.{note_str}"

    if action == "list":
        if not target.is_dir():
            return f"Error: '{rel}' is not a directory."
        entries = []
        for child in sorted(target.iterdir()):
            if child.name.startswith(".bak.") or ".bak." in child.name:
                continue
            kind = "dir" if child.is_dir() else f"file ({child.stat().st_size}B)"
            entries.append(f"- {child.name} [{kind}]")
        return f"[{rel or '.'}]\n" + ("\n".join(entries) if entries else "(empty directory)")

    if action == "search":
        query = str(args.get("query") or "").strip()
        if not query:
            return "Error: 'query' is required for search."
        glob_pat = str(args.get("glob") or "").strip()
        hits: list[str] = []
        files = [target] if target.is_file() else sorted(target.rglob("*"))
        for fpath in files:
            if not fpath.is_file() or ".orgos" in fpath.parts or ".bak." in fpath.name:
                continue
            if glob_pat and not fnmatch.fnmatch(fpath.name, glob_pat):
                continue
            try:
                text = fpath.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            frel = fpath.resolve().relative_to(ctx.workspace_root.resolve()).as_posix()
            for lineno, line in enumerate(text.splitlines(), start=1):
                if query.lower() in line.lower():
                    hits.append(f"./{frel}:{lineno}: {line.strip()[:180]}")
                    if len(hits) >= 80:
                        break
            if len(hits) >= 80:
                break
        return "\n".join(hits) if hits else "(no matches)"

    if action == "mkdir":
        target.mkdir(parents=True, exist_ok=True)
        return f"Created directory ./{rel}."

    if action == "diff":
        other_raw = str(args.get("new_path") or "").strip()
        if not other_raw:
            return "Error: 'new_path' is required for diff."
        other = resolve_safe_path(ctx.workspace_root, other_raw, allow_root=False)
        a_lines = target.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
        b_lines = other.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
        diff_txt = "".join(difflib.unified_diff(a_lines, b_lines, fromfile=rel, tofile=other_raw))
        return diff_txt[:16000] if diff_txt else "No differences."

    if action == "move":
        dest_raw = str(args.get("new_path") or "").strip()
        if not dest_raw:
            return "Error: 'new_path' is required for move."
        dest = resolve_safe_path(ctx.workspace_root, dest_raw, allow_root=False)
        ensure_mutation_allowed(
            ctx.workspace_root, dest, self_evolution_mode=ctx.config.self_evolution_mode
        )
        dest.parent.mkdir(parents=True, exist_ok=True)
        backup_if_protected(ctx.workspace_root, target)
        backup_if_protected(ctx.workspace_root, dest)
        shutil.move(str(target), str(dest))
        drel = dest.resolve().relative_to(ctx.workspace_root.resolve()).as_posix()
        return f"Moved ./{rel} -> ./{drel}."

    if action == "delete":
        if not target.exists():
            return f"Error: './{rel}' does not exist."
        if target.is_dir():
            shutil.rmtree(target)
            return f"Deleted directory ./{rel}."
        bk = backup_if_protected(ctx.workspace_root, target)
        target.unlink()
        bk_note = f" (backup: {bk.name})" if bk else ""
        return f"Deleted file ./{rel}{bk_note}."

    return f"Error: Unknown file_actions action '{action}'."


def _handle_run_shell(ctx: ToolContext, args: dict[str, Any]) -> str:
    command = str(args.get("command") or "").strip()
    if not command:
        return "Error: 'command' is required for run_shell."
    timeout = min(120, max(1, int(args.get("timeout_seconds") or 30)))

    report = assess_shell_risk(command, auto_approve_levels=ctx.config.auto_approve_levels)
    ctx.db.log_audit(
        ctx.actor,
        "shell_risk_assessed",
        {"command": command, "risk": report.to_dict()},
        mission_id=ctx.mission_id,
    )
    if ctx.on_event:
        ctx.on_event("risk_assessed", {"task_id": ctx.task_id, "actor": ctx.actor, "command": command, "risk": report.to_dict()})

    if report.disposition == "force_reject" and report.syntax_errors:
        return f"Rejected by risk engine ({report.risk_level}, score {report.risk_score}): {report.reason}"

    if report.requires_confirmation:
        if ctx.approval_handler is None:
            return (
                f"Blocked: command requires human approval ({report.risk_level}, score {report.risk_score}: {report.reason}) "
                "but no approval channel is attached."
            )
        approved, note = ctx.approval_handler(ctx.task_id, "run_shell", command, report)
        if not approved:
            return f"Rejected by operator ({report.risk_level}, score {report.risk_score}). {note}".strip()

    try:
        proc = subprocess.run(
            ["/bin/sh", "-c", command],
            cwd=str(ctx.workspace_root),
            capture_output=True,
            text=True,
            timeout=timeout,
            env={**os.environ, "ORGOS_WORKSPACE": str(ctx.workspace_root)},
        )
        stdout = (proc.stdout or "").strip()
        stderr = (proc.stderr or "").strip()
        out_parts = [f"[exit_code={proc.returncode}, risk={report.risk_level}/{report.risk_score}]"]
        if stdout:
            out_parts.append(stdout[:12000])
        if stderr:
            out_parts.append("--- stderr ---\n" + stderr[:4000])
        return "\n".join(out_parts)
    except subprocess.TimeoutExpired:
        return f"Error: command timed out after {timeout}s."
    except OSError as exc:
        return f"Error executing command: {exc}"


def _handle_memory(ctx: ToolContext, args: dict[str, Any]) -> str:
    action = str(args.get("action") or "").strip().lower()
    scope = str(args.get("scope") or "session").strip().lower()

    if action == "add":
        key = str(args.get("key") or "").strip()
        content = str(args.get("content") or "").strip()
        if not key or not content:
            return "Error: 'key' and 'content' are required for memory add."
        entry = ctx.memory.add(
            scope=scope,
            key=key,
            content=content,
            tags=args.get("tags") or [],
            mission_id=ctx.mission_id,
            self_evolution_mode=ctx.config.self_evolution_mode,
        )
        return f"Stored memory [{entry['scope']}:{entry['key']}]."

    if action == "get":
        key = str(args.get("key") or "").strip()
        if not key:
            return "Error: 'key' is required for memory get."
        entry = ctx.memory.get(scope=scope, key=key, mission_id=ctx.mission_id)
        if not entry:
            return f"No memory found for '{key}' in scope '{scope}'."
        return json.dumps(entry, ensure_ascii=False, indent=2)

    if action == "list":
        entries = ctx.memory.list_entries(scope=scope, mission_id=ctx.mission_id)
        if not entries:
            return f"(no memories in scope '{scope}')"
        return "\n".join(f"- [{e['scope']}] {e['key']}: {e['content'][:160]}" for e in entries)

    if action == "search":
        query = str(args.get("query") or "").strip()
        if not query:
            return "Error: 'query' is required for memory search."
        entries = ctx.memory.search(query=query, scope=scope, mission_id=ctx.mission_id)
        if not entries:
            return f"No memories match '{query}'."
        return "\n".join(f"- [{e['scope']}] {e['key']}: {e['content'][:220]}" for e in entries)

    if action == "delete":
        key = str(args.get("key") or "").strip()
        if not key:
            return "Error: 'key' is required for memory delete."
        ok = ctx.memory.delete(scope=scope, key=key, mission_id=ctx.mission_id)
        return f"Deleted memory [{scope}:{key}]." if ok else f"No memory '{key}' in scope '{scope}'."

    return f"Error: Unknown memory action '{action}'."


def _handle_use_skill(ctx: ToolContext, args: dict[str, Any]) -> str:
    name = str(args.get("skill_name") or "").strip()
    if not name:
        return "Error: 'skill_name' is required."
    spec = get_skill(ctx.workspace_root, name)
    if spec is None:
        return f"Error: Skill '{name}' not found."
    ctx.loaded_skills.add(spec.name)
    if ctx.on_event:
        ctx.on_event("skill_loaded", {"mission_id": ctx.mission_id, "task_id": ctx.task_id, "skill": spec.name})
    return (
        f"INTERNAL CONTEXT - DYNAMICALLY LOADED SKILL: {spec.name} (v{spec.version}, "
        f"{'verified' if spec.verified else 'draft'})\n"
        f"[Skill directory: ./{spec.rel_dir}]\n\n{spec.instructions}"
    )


def _handle_skill_read(ctx: ToolContext, args: dict[str, Any]) -> str:
    name = str(args.get("skill_name") or "").strip()
    action = str(args.get("action") or "list").strip().lower()
    rel_path = str(args.get("path") or ".")
    return read_skill_resource(ctx.workspace_root, name, action=action, rel_path=rel_path)


def _handle_recruit_role(ctx: ToolContext, args: dict[str, Any]) -> str:
    if not ctx.config.auto_recruit_roles:
        return "Error: Dynamic role recruitment is disabled in settings."
    role = RoleSpec(
        id=str(args.get("id") or ""),
        name=str(args.get("name") or ""),
        department=str(args.get("department") or "Specialists"),
        description=str(args.get("description") or ""),
        emoji=str(args.get("emoji") or "🧩"),
        allowed_tools=list(args.get("allowed_tools") or ["file_actions", "memory", "use_skill", "skill_read"]),
        system_prompt=str(args.get("system_prompt") or ""),
    )
    saved, backup_rel = save_role(ctx.workspace_root, role, create_backup=True)
    if ctx.on_event:
        ctx.on_event("role_recruited", {"mission_id": ctx.mission_id, "role": saved.to_dict()})
    bk_note = f" (backup: {backup_rel})" if backup_rel else ""
    return f"Recruited specialist role '{saved.id}' ({saved.name}) at ./{saved.file_path}{bk_note}."


def _handle_mission_tasks(ctx: ToolContext, args: dict[str, Any]) -> str:
    action = str(args.get("action") or "").strip().lower()
    if action == "list":
        tasks = ctx.db.list_tasks(ctx.mission_id)
        return "\n".join(f"- [{t['status']}] {t['task_id']} ({t['role_id']}): {t['title']}" for t in tasks) or "(no tasks)"
    if action == "add":
        title = str(args.get("title") or "").strip()
        desc = str(args.get("description") or title).strip()
        if not title:
            return "Error: 'title' is required to add a task."
        existing = ctx.db.list_tasks(ctx.mission_id)
        tid = f"{ctx.mission_id}_t{len(existing) + 1}"
        task = ctx.db.upsert_task(ctx.mission_id, tid, ctx.actor, title, desc)
        return f"Added task {task['task_id']}: {task['title']}"
    if action == "update_status":
        tid = str(args.get("task_id") or ctx.task_id).strip()
        status = str(args.get("status") or "").strip().lower()
        if status not in ("pending", "in_progress", "completed", "failed"):
            return "Error: status must be pending, in_progress, completed, or failed."
        updated = ctx.db.update_task(tid, status=status)
        if not updated:
            return f"Error: task '{tid}' not found."
        return f"Updated task {tid} -> {status}."
    if action == "mark_accomplished":
        ctx.mission_accomplished = True
        ctx.final_report = str(args.get("final_report") or "").strip()
        return "Task marked accomplished."
    return f"Error: Unknown mission_tasks action '{action}'."


def execute_tool(ctx: ToolContext, tool_name: str, raw_args: dict[str, Any] | str) -> str:
    """Unified tool dispatcher with clean error reporting and audit logging."""
    if isinstance(raw_args, str):
        try:
            args = json.loads(raw_args) if raw_args.strip() else {}
        except json.JSONDecodeError as exc:
            return f"Error: invalid JSON arguments for {tool_name}: {exc}"
    else:
        args = dict(raw_args or {})

    try:
        if tool_name == "file_actions":
            res = _handle_file_actions(ctx, args)
        elif tool_name == "run_shell":
            res = _handle_run_shell(ctx, args)
        elif tool_name == "memory":
            res = _handle_memory(ctx, args)
        elif tool_name == "use_skill":
            res = _handle_use_skill(ctx, args)
        elif tool_name == "skill_read":
            res = _handle_skill_read(ctx, args)
        elif tool_name == "recruit_role":
            res = _handle_recruit_role(ctx, args)
        elif tool_name == "mission_tasks":
            res = _handle_mission_tasks(ctx, args)
        else:
            res = f"Error: Unknown tool '{tool_name}'."
    except Exception as exc:
        res = f"Error in {tool_name}: {exc}"

    ctx.db.log_audit(
        ctx.actor,
        f"tool:{tool_name}",
        {"task_id": ctx.task_id, "args": args, "result_preview": res[:400]},
        mission_id=ctx.mission_id,
    )
    return res[:20000]
