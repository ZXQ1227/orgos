"""Zero-dependency HTTP + SSE server serving the OrgOS REST API and Minimalist Web Workbench."""

from __future__ import annotations

import json
import mimetypes
import queue
import subprocess
import sys
import urllib.parse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from orgos.config import save_config
from orgos.engine import OrgOSEngine
from orgos.llm import OpenAICompatClient
from orgos.roles import RoleSpec, delete_role, list_roles, save_role
from orgos.skills import delete_skill, list_skills, rollback_skill, save_skill, verify_skill
from orgos.workspace import backup_if_protected, ensure_mutation_allowed, resolve_safe_path

WEB_DIR = Path(__file__).parent / "web"


class OrgOSHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, server_address: tuple[str, int], engine: OrgOSEngine) -> None:
        super().__init__(server_address, OrgOSRequestHandler)
        self.engine = engine


class OrgOSRequestHandler(BaseHTTPRequestHandler):
    server: OrgOSHTTPServer

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _send_json(self, payload: Any, status: int = HTTPStatus.OK) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        raw = self.rfile.read(length).decode("utf-8", errors="replace")
        return json.loads(raw) if raw.strip() else {}

    def _serve_static(self, rel_name: str) -> None:
        safe = (WEB_DIR / rel_name.lstrip("/")).resolve()
        try:
            safe.relative_to(WEB_DIR.resolve())
        except ValueError:
            self._send_json({"error": "Forbidden"}, HTTPStatus.FORBIDDEN)
            return
        if not safe.is_file():
            self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)
            return
        ctype, _ = mimetypes.guess_type(str(safe))
        ctype = ctype or "application/octet-stream"
        content_type = (
            f"{ctype}; charset=utf-8"
            if ctype.startswith(("text/", "application/javascript", "application/json"))
            else ctype
        )
        data = safe.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    def _serve_sse(self) -> None:
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.end_headers()

        sub = self.server.engine.subscribe()
        try:
            self.wfile.write(b"event: connected\ndata: {}\n\n")
            self.wfile.flush()
            while True:
                try:
                    packet = sub.get(timeout=15.0)
                    ev = packet["event"]
                    data = json.dumps(packet["data"], ensure_ascii=False)
                    chunk = f"event: {ev}\ndata: {data}\n\n".encode("utf-8")
                    self.wfile.write(chunk)
                    self.wfile.flush()
                except queue.Empty:
                    self.wfile.write(b": keepalive\n\n")
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            self.server.engine.unsubscribe(sub)

    # -- HTTP Verbs ----------------------------------------------------------

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)
        eng = self.server.engine

        try:
            if path in ("/", "/index.html"):
                self._serve_static("index.html")
                return
            if path in ("/style.css", "/app.js", "/orgos-icon.png", "/orgos-logo.png"):
                self._serve_static(path.lstrip("/"))
                return
            if path == "/api/health":
                self._send_json({"ok": True, "workspace": str(eng.workspace_root)})
                return
            if path == "/api/events":
                self._serve_sse()
                return
            if path == "/api/bootstrap":
                self._send_json(eng.bootstrap_state())
                return
            if path == "/api/missions":
                self._send_json({"missions": eng.db.list_missions()})
                return
            if path.startswith("/api/missions/"):
                mid = path.split("/")[3]
                mission = eng.db.get_mission(mid)
                if not mission:
                    self._send_json({"error": "Mission not found"}, HTTPStatus.NOT_FOUND)
                    return
                self._send_json(
                    {
                        "mission": mission,
                        "tasks": eng.db.list_tasks(mid),
                        "messages": eng.db.list_messages(mid),
                        "deliverables": eng.db.list_deliverables(mid),
                        "approvals": eng.db.list_approvals(mid),
                        "audit": eng.db.list_audit(mid, limit=60),
                    }
                )
                return
            if path == "/api/roles":
                self._send_json({"roles": [r.to_dict() for r in list_roles(eng.workspace_root)]})
                return
            if path == "/api/skills":
                self._send_json({"skills": [s.to_dict() for s in list_skills(eng.workspace_root)]})
                return
            if path == "/api/memory":
                scope = (qs.get("scope") or ["all"])[0]
                self._send_json({"entries": eng.memory.list_entries(scope=scope)})
                return
            if path == "/api/deliverables/read":
                rel = (qs.get("path") or [""])[0]
                target = resolve_safe_path(eng.workspace_root, rel, allow_root=False)
                if not target.is_file():
                    self._send_json({"error": "File not found"}, HTTPStatus.NOT_FOUND)
                    return
                self._send_json(
                    {
                        "path": target.resolve().relative_to(eng.workspace_root.resolve()).as_posix(),
                        "content": target.read_text(encoding="utf-8", errors="replace"),
                    }
                )
                return
            if path == "/api/company":
                txt = (eng.workspace_root / "company.md").read_text(encoding="utf-8", errors="replace")
                self._send_json({"content": txt})
                return
            if path == "/api/config":
                self._send_json({"config": eng.config.to_public_dict()})
                return

            self._send_json({"error": f"Unknown route: {path}"}, HTTPStatus.NOT_FOUND)
        except Exception as exc:
            self._send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        eng = self.server.engine

        try:
            body = self._read_json()

            if path == "/api/missions":
                goal = str(body.get("goal") or "").strip()
                if not goal:
                    self._send_json({"error": "Goal cannot be empty."}, HTTPStatus.BAD_REQUEST)
                    return
                mission = eng.start_mission_async(goal, title=body.get("title"))
                self._send_json({"mission": mission}, HTTPStatus.CREATED)
                return

            parts = [p for p in path.split("/") if p]
            # POST /api/missions/<id>/followup
            if len(parts) == 4 and parts[0] == "api" and parts[1] == "missions" and parts[3] == "followup":
                mission = eng.continue_mission_async(parts[2], str(body.get("text") or ""))
                self._send_json({"mission": mission})
                return

            # POST /api/missions/<id>/steer
            if len(parts) == 4 and parts[0] == "api" and parts[1] == "missions" and parts[3] == "steer":
                msg = eng.inject_steering(parts[2], str(body.get("text") or ""))
                self._send_json({"message": msg})
                return

            # POST /api/missions/<id>/stop
            if len(parts) == 4 and parts[0] == "api" and parts[1] == "missions" and parts[3] == "stop":
                eng.stop_mission(parts[2])
                self._send_json({"ok": True})
                return

            # POST /api/approvals/<id>
            if len(parts) == 3 and parts[0] == "api" and parts[1] == "approvals":
                apr = eng.resolve_approval(
                    parts[2], approved=bool(body.get("approved")), note=str(body.get("note") or "")
                )
                if not apr:
                    self._send_json({"error": "Approval not found"}, HTTPStatus.NOT_FOUND)
                    return
                self._send_json({"approval": apr})
                return

            # POST /api/roles
            if path == "/api/roles":
                role = RoleSpec(
                    id=str(body.get("id") or ""),
                    name=str(body.get("name") or ""),
                    department=str(body.get("department") or "General"),
                    description=str(body.get("description") or ""),
                    agent_type=str(body.get("agent_type") or "llm"),
                    emoji=str(body.get("emoji") or "🤖"),
                    enabled=bool(body.get("enabled", True)),
                    builtin=bool(body.get("builtin", False)),
                    model=str(body.get("model") or ""),
                    allowed_tools=list(
                        body.get("allowed_tools") or ["file_actions", "run_shell", "memory", "use_skill", "skill_read"]
                    ),
                    allowed_skills=list(body.get("allowed_skills") or []),
                    max_iterations=int(body.get("max_iterations") or 8),
                    system_prompt=str(body.get("system_prompt") or ""),
                )
                saved, bk = save_role(eng.workspace_root, role, create_backup=True)
                self._send_json({"role": saved.to_dict(), "backup": bk})
                return

            # POST /api/skills
            if path == "/api/skills":
                saved, bk = save_skill(
                    eng.workspace_root,
                    name=str(body.get("name") or ""),
                    description=str(body.get("description") or ""),
                    instructions=str(body.get("instructions") or ""),
                    enabled=bool(body.get("enabled", True)),
                    verified=bool(body.get("verified", False)),
                    author=str(body.get("author") or "founder"),
                    tags=list(body.get("tags") or []),
                    create_backup=True,
                )
                self._send_json({"skill": saved.to_dict(), "backup": bk})
                return

            # POST /api/skills/<name>/verify
            if len(parts) == 4 and parts[0] == "api" and parts[1] == "skills" and parts[3] == "verify":
                res = verify_skill(eng.workspace_root, parts[2])
                self._send_json(res, HTTPStatus.OK if res["ok"] else HTTPStatus.BAD_REQUEST)
                return

            # POST /api/skills/<name>/rollback
            if len(parts) == 4 and parts[0] == "api" and parts[1] == "skills" and parts[3] == "rollback":
                restored = rollback_skill(eng.workspace_root, parts[2], str(body.get("backup") or ""))
                self._send_json({"skill": restored.to_dict()})
                return

            # POST /api/memory
            if path == "/api/memory":
                entry = eng.memory.add(
                    scope=str(body.get("scope") or "evolution"),
                    key=str(body.get("key") or ""),
                    content=str(body.get("content") or ""),
                    tags=list(body.get("tags") or []),
                    self_evolution_mode=eng.config.self_evolution_mode,
                )
                self._send_json({"entry": entry})
                return

            # POST /api/config/fetch-models
            if path == "/api/config/fetch-models":
                raw_key = body.get("api_key")
                key_override = None if (not raw_key or str(raw_key).startswith("••••")) else str(raw_key)
                base_override = str(body.get("api_base_url") or "").strip() or None
                models = OpenAICompatClient(eng.config).fetch_models(
                    api_base_url=base_override, api_key=key_override
                )
                if models:
                    eng.update_config({"model_catalog": models[:60]})
                self._send_json({"models": models})
                return

            # POST /api/config/test
            if path == "/api/config/test":
                raw_key = body.get("api_key")
                key_override = None if (not raw_key or str(raw_key).startswith("••••")) else str(raw_key)
                base_override = str(body.get("api_base_url") or "").strip() or None
                model_override = str(body.get("model") or "").strip() or None
                result = OpenAICompatClient(eng.config).test_connection(
                    api_base_url=base_override, api_key=key_override, model=model_override
                )
                self._send_json(result)
                return

            # POST /api/profiles
            if path == "/api/profiles":
                prof = eng.config.save_profile(
                    name=str(body.get("name") or ""),
                    api_base_url=str(body.get("api_base_url") or eng.config.api_base_url),
                    model=str(body.get("model") or eng.config.model),
                    api_key=body.get("api_key"),
                    profile_id=body.get("id"),
                )
                save_config(eng.workspace_root, eng.config)
                self._send_json({"profile": prof, "config": eng.config.to_public_dict()})
                return

            # POST /api/profiles/<id>/apply
            if len(parts) == 4 and parts[0] == "api" and parts[1] == "profiles" and parts[3] == "apply":
                prof = eng.config.apply_profile(parts[2])
                save_config(eng.workspace_root, eng.config)
                self._send_json(
                    {
                        "profile": prof,
                        "config": eng.config.to_public_dict(),
                        "mode": "openai" if OpenAICompatClient(eng.config).has_live_credentials else "demo",
                    }
                )
                return

            # POST /api/workspace/switch
            if path == "/api/workspace/switch":
                new_path = str(body.get("path") or "").strip()
                if not new_path:
                    self._send_json({"error": "Workspace path cannot be empty."}, HTTPStatus.BAD_REQUEST)
                    return
                state = eng.switch_workspace(new_path)
                self._send_json(state)
                return

            # POST /api/workspace/pick (native macOS folder chooser)
            if path == "/api/workspace/pick":
                if sys.platform != "darwin":
                    self._send_json({"error": "Native folder picker is only available on macOS."}, HTTPStatus.BAD_REQUEST)
                    return
                proc = subprocess.run(
                    ["/usr/bin/osascript", "-e", 'POSIX path of (choose folder with prompt "选择 OrgOS 工作区目录")'],
                    capture_output=True,
                    text=True,
                    timeout=120,
                )
                if proc.returncode != 0 or not proc.stdout.strip():
                    self._send_json({"cancelled": True})
                    return
                chosen = proc.stdout.strip().rstrip("/")
                state = eng.switch_workspace(chosen)
                self._send_json({"cancelled": False, **state})
                return

            # POST /api/workspace/reveal (open in Finder / file manager)
            if path == "/api/workspace/reveal":
                rel = str(body.get("path") or ".").strip()
                target = resolve_safe_path(eng.workspace_root, rel, allow_root=True)
                if not target.exists():
                    self._send_json({"error": "Path does not exist."}, HTTPStatus.NOT_FOUND)
                    return
                if sys.platform == "darwin":
                    cmd = ["/usr/bin/open", "-R", str(target)] if target.is_file() else ["/usr/bin/open", str(target)]
                else:
                    cmd = ["xdg-open", str(target.parent if target.is_file() else target)]
                subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                self._send_json({"ok": True, "path": str(target)})
                return

            self._send_json({"error": f"Unknown route: {path}"}, HTTPStatus.NOT_FOUND)
        except Exception as exc:
            self._send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)

    def do_PUT(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        eng = self.server.engine
        try:
            body = self._read_json()
            if path == "/api/config":
                cfg = eng.update_config(body)
                self._send_json(
                    {
                        "config": cfg.to_public_dict(),
                        "mode": "openai" if OpenAICompatClient(cfg).has_live_credentials else "demo",
                    }
                )
                return
            if path == "/api/company":
                cpath = eng.workspace_root / "company.md"
                backup_if_protected(eng.workspace_root, cpath)
                cpath.write_text(str(body.get("content") or ""), encoding="utf-8")
                self._send_json({"ok": True})
                return
            if path == "/api/deliverables/write":
                rel = str(body.get("path") or "").strip()
                content = str(body.get("content") or "")
                target = resolve_safe_path(eng.workspace_root, rel, allow_root=False)
                ensure_mutation_allowed(
                    eng.workspace_root, target, self_evolution_mode=eng.config.self_evolution_mode
                )
                target.parent.mkdir(parents=True, exist_ok=True)
                backup_if_protected(eng.workspace_root, target)
                target.write_text(content, encoding="utf-8")
                self._send_json(
                    {
                        "ok": True,
                        "path": target.resolve().relative_to(eng.workspace_root.resolve()).as_posix(),
                        "bytes": len(content.encode("utf-8")),
                    }
                )
                return
            self._send_json({"error": f"Unknown route: {path}"}, HTTPStatus.NOT_FOUND)
        except Exception as exc:
            self._send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)

    def do_DELETE(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)
        eng = self.server.engine
        parts = [p for p in path.split("/") if p]
        try:
            if len(parts) == 3 and parts[0] == "api" and parts[1] == "missions":
                ok = eng.db.delete_mission(parts[2])
                self._send_json({"deleted": ok})
                return
            if len(parts) == 3 and parts[0] == "api" and parts[1] == "roles":
                ok = delete_role(eng.workspace_root, parts[2])
                self._send_json({"deleted": ok})
                return
            if len(parts) == 3 and parts[0] == "api" and parts[1] == "skills":
                ok = delete_skill(eng.workspace_root, parts[2])
                self._send_json({"deleted": ok})
                return
            if len(parts) == 3 and parts[0] == "api" and parts[1] == "profiles":
                ok = eng.config.delete_profile(parts[2])
                save_config(eng.workspace_root, eng.config)
                self._send_json({"deleted": ok, "config": eng.config.to_public_dict()})
                return
            if path == "/api/memory":
                scope = (qs.get("scope") or ["evolution"])[0]
                key = (qs.get("key") or [""])[0]
                ok = eng.memory.delete(scope=scope, key=key)
                self._send_json({"deleted": ok})
                return
            self._send_json({"error": f"Unknown route: {path}"}, HTTPStatus.NOT_FOUND)
        except Exception as exc:
            self._send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
