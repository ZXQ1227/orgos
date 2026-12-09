"""Minimal Viable Closed-Loop Autonomous AI Company Engine (with SSE Streaming, Follow-up & Workspace Switch)."""

from __future__ import annotations

import json
import queue
import re
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from orgos.config import OrgOSConfig, load_config, save_config
from orgos.db import OrgOSDB
from orgos.llm import OpenAICompatClient
from orgos.memory import MemoryStore
from orgos.risk import RiskReport
from orgos.roles import RoleSpec, ensure_seed_roles, get_role, list_roles, save_role
from orgos.skills import ensure_seed_skills, get_skill, list_skills, render_skill_index, save_skill, verify_skill
from orgos.tools import ToolContext, execute_tool, get_tool_schemas
from orgos.workspace import ensure_workspace_layout


def parse_explicit_invocations(text: str) -> dict[str, list[str]]:
    """Extract inline directives: {role:x}, {skill:x}, {tool:x}."""
    return {
        "roles": re.findall(r"\{role:([a-zA-Z0-9_-]+)\}", text),
        "skills": re.findall(r"\{skill:([a-zA-Z0-9_-]+)\}", text),
        "tools": re.findall(r"\{tool:([a-zA-Z0-9_-]+)\}", text),
    }


def _extract_json_object(raw: str) -> dict[str, Any]:
    cleaned = raw.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, flags=re.DOTALL)
    if fence:
        cleaned = fence.group(1)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        cleaned = cleaned[start : end + 1]
    return json.loads(cleaned)


class OrgOSEngine:
    """Orchestrates the 6-step autonomous company loop with SSE streaming, follow-ups, steering & risk approvals."""

    def __init__(self, workspace_root: Path, repo_root: Path | None = None) -> None:
        self.repo_root = repo_root
        self._ws_lock = threading.RLock()

        self._subscribers_lock = threading.Lock()
        self._subscribers: list[queue.Queue[dict[str, Any]]] = []

        self._steering_lock = threading.Lock()
        self._steering_inbox: dict[str, list[str]] = {}
        self._cancel_flags: dict[str, threading.Event] = {}

        self._approvals_lock = threading.Lock()
        self._approval_waiters: dict[str, tuple[threading.Event, dict[str, Any]]] = {}

        self.db: OrgOSDB | None = None  # type: ignore[assignment]
        self._bind_workspace(workspace_root)

    def _bind_workspace(self, workspace_root: Path) -> None:
        with self._ws_lock:
            if self.db is not None:
                try:
                    self.db.close()
                except Exception:
                    pass
            self.workspace_root = ensure_workspace_layout(workspace_root)
            ensure_seed_roles(self.workspace_root)
            ensure_seed_skills(self.workspace_root)
            self.config: OrgOSConfig = load_config(self.workspace_root, repo_root=self.repo_root)
            self.db = OrgOSDB(self.workspace_root / ".orgos" / "orgos.db")
            self.memory = MemoryStore(self.workspace_root)

    def switch_workspace(self, new_workspace_path: str | Path) -> dict[str, Any]:
        """Switch active workspace directory live without restarting the server."""
        target = Path(new_workspace_path).expanduser().resolve()
        if target.exists() and not target.is_dir():
            raise ValueError(f"Path '{target}' exists and is not a directory.")
        # Carry current API config to a brand-new workspace if it has no config.json yet
        prev_cfg = self.config
        had_config = (target / ".orgos" / "config.json").is_file()
        self._bind_workspace(target)
        if not had_config and (prev_cfg.api_key or prev_cfg.profiles):
            self.config.api_base_url = prev_cfg.api_base_url
            self.config.api_key = prev_cfg.api_key
            self.config.model = prev_cfg.model
            self.config.profiles = list(prev_cfg.profiles)
            self.config.active_profile_id = prev_cfg.active_profile_id
            self.config.language = prev_cfg.language
            self.config.theme = prev_cfg.theme
            save_config(self.workspace_root, self.config)
        state = self.bootstrap_state()
        self.emit("workspace_switched", {"workspace": str(self.workspace_root)})
        return state

    def close(self) -> None:
        if self.db is not None:
            self.db.close()

    # -- SSE Event Bus -------------------------------------------------------

    def subscribe(self) -> queue.Queue[dict[str, Any]]:
        q: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=512)
        with self._subscribers_lock:
            self._subscribers.append(q)
        return q

    def unsubscribe(self, q: queue.Queue[dict[str, Any]]) -> None:
        with self._subscribers_lock:
            if q in self._subscribers:
                self._subscribers.remove(q)

    def emit(self, event_type: str, payload: dict[str, Any]) -> None:
        packet = {"event": event_type, "data": payload}
        with self._subscribers_lock:
            dead: list[queue.Queue[dict[str, Any]]] = []
            for q in self._subscribers:
                try:
                    q.put_nowait(packet)
                except queue.Full:
                    dead.append(q)
            for d in dead:
                self._subscribers.remove(d)

    # -- Config & State Helpers ----------------------------------------------

    def update_config(self, patch: dict[str, Any]) -> OrgOSConfig:
        for key, val in patch.items():
            if key == "api_key":
                if isinstance(val, str) and val.strip() and not val.startswith("••••"):
                    self.config.api_key = val.strip()
                elif val == "":
                    self.config.api_key = ""
            elif key == "profiles":
                continue
            elif hasattr(self.config, key) and val is not None:
                setattr(self.config, key, val)
        save_config(self.workspace_root, self.config)
        self.emit("config_updated", self.config.to_public_dict())
        return self.config

    def bootstrap_state(self) -> dict[str, Any]:
        company_md = (self.workspace_root / "company.md").read_text(encoding="utf-8", errors="replace")
        return {
            "workspace": str(self.workspace_root),
            "config": self.config.to_public_dict(),
            "mode": "openai" if OpenAICompatClient(self.config).has_live_credentials else "demo",
            "company_md": company_md,
            "roles": [r.to_dict() for r in list_roles(self.workspace_root)],
            "skills": [s.to_dict() for s in list_skills(self.workspace_root)],
            "memory": self.memory.list_entries(scope="all"),
            "missions": self.db.list_missions(limit=40),
            "approvals": self.db.list_approvals(),
            "deliverables": self.db.list_deliverables(),
        }

    # -- Mid-Turn Steering & Cancellation ------------------------------------

    def inject_steering(self, mission_id: str, text: str) -> dict[str, Any]:
        clean = text.strip()
        if not clean:
            raise ValueError("Steering message cannot be empty.")
        with self._steering_lock:
            self._steering_inbox.setdefault(mission_id, []).append(clean)
        msg = self.db.add_message(mission_id, "user", clean, actor="founder", kind="steering")
        self.emit("steering_injected", {"mission_id": mission_id, "message": msg})
        return msg

    def _drain_steering(self, mission_id: str) -> list[str]:
        with self._steering_lock:
            return self._steering_inbox.pop(mission_id, [])

    def stop_mission(self, mission_id: str) -> bool:
        ev = self._cancel_flags.get(mission_id)
        if ev:
            ev.set()
        for apr in self.db.list_approvals(mission_id):
            if apr["status"] == "pending":
                self.resolve_approval(apr["approval_id"], approved=False, note="Mission stopped by founder.")
        self.db.update_mission(mission_id, status="stopped")
        self.emit("mission_updated", {"mission": self.db.get_mission(mission_id)})
        return True

    def _is_cancelled(self, mission_id: str) -> bool:
        ev = self._cancel_flags.get(mission_id)
        return bool(ev and ev.is_set())

    # -- Inline Risk Approval Gate -------------------------------------------

    def _wait_for_approval(
        self, mission_id: str, task_id: str, actor: str, tool_name: str, summary: str, report: RiskReport
    ) -> tuple[bool, str]:
        apr = self.db.create_approval(mission_id, task_id, actor, tool_name, summary, report.to_dict())
        waiter = threading.Event()
        holder: dict[str, Any] = {"approved": False, "note": "Timed out waiting for operator decision."}
        with self._approvals_lock:
            self._approval_waiters[apr["approval_id"]] = (waiter, holder)

        self.db.add_message(
            mission_id,
            "system",
            f"Approval required ({report.risk_level}, score {report.risk_score}): `{summary}`",
            actor=actor,
            kind="approval_request",
            metadata={"approval": apr},
        )
        self.emit("approval_required", {"mission_id": mission_id, "approval": apr})

        waited = 0.0
        while waited < 600.0:
            if waiter.wait(timeout=0.5):
                break
            if self._is_cancelled(mission_id):
                holder["approved"] = False
                holder["note"] = "Mission cancelled."
                self.db.resolve_approval(apr["approval_id"], False, "Mission cancelled.")
                break
            waited += 0.5

        with self._approvals_lock:
            self._approval_waiters.pop(apr["approval_id"], None)

        return bool(holder["approved"]), str(holder.get("note") or "")

    def resolve_approval(self, approval_id: str, *, approved: bool, note: str = "") -> dict[str, Any] | None:
        updated = self.db.resolve_approval(approval_id, approved, note)
        with self._approvals_lock:
            entry = self._approval_waiters.get(approval_id)
            if entry:
                waiter, holder = entry
                holder["approved"] = approved
                holder["note"] = note
                waiter.set()
        if updated:
            self.emit("approval_resolved", {"mission_id": updated["mission_id"], "approval": updated})
        return updated

    # -- Mission Launch & Multi-Turn Follow-up -------------------------------

    def start_mission_async(self, goal: str, *, title: str | None = None) -> dict[str, Any]:
        mission = self.db.create_mission(goal=goal, title=title, execution_mode=self.config.execution_mode)
        mid = mission["mission_id"]
        self._cancel_flags[mid] = threading.Event()
        user_msg = self.db.add_message(mid, "user", goal, actor="founder", kind="goal")
        self.emit("mission_created", {"mission": mission, "message": user_msg})

        t = threading.Thread(target=self.run_mission, args=(mid,), daemon=True, name=f"orgos-{mid}")
        t.start()
        return mission

    def continue_mission_async(self, mission_id: str, followup_prompt: str) -> dict[str, Any]:
        """Continue an existing mission with a multi-turn follow-up request."""
        mission = self.db.get_mission(mission_id)
        if not mission:
            raise ValueError(f"Mission '{mission_id}' not found.")
        clean = followup_prompt.strip()
        if not clean:
            raise ValueError("Follow-up request cannot be empty.")

        self._cancel_flags[mission_id] = threading.Event()
        msg = self.db.add_message(mission_id, "user", clean, actor="founder", kind="followup")
        self.db.update_mission(mission_id, status="planning")
        self.emit("message", {"mission_id": mission_id, "message": msg})
        self.emit("mission_updated", {"mission": self.db.get_mission(mission_id)})

        t = threading.Thread(
            target=self.continue_mission,
            args=(mission_id, clean),
            daemon=True,
            name=f"orgos-followup-{mission_id}",
        )
        t.start()
        return self.db.get_mission(mission_id) or mission

    def run_mission(self, mission_id: str) -> dict[str, Any]:
        mission = self.db.get_mission(mission_id)
        if not mission:
            raise ValueError(f"Mission '{mission_id}' not found.")
        return self._execute_cycle(mission_id, objective=mission["goal"], is_followup=False)

    def continue_mission(self, mission_id: str, followup_prompt: str) -> dict[str, Any]:
        mission = self.db.get_mission(mission_id)
        if not mission:
            raise ValueError(f"Mission '{mission_id}' not found.")
        return self._execute_cycle(mission_id, objective=followup_prompt, is_followup=True)

    def _execute_cycle(self, mission_id: str, *, objective: str, is_followup: bool) -> dict[str, Any]:
        mission = self.db.get_mission(mission_id)
        assert mission is not None
        self._cancel_flags.setdefault(mission_id, threading.Event())
        client = OpenAICompatClient(self.config)
        directives = parse_explicit_invocations(objective)

        try:
            self.db.update_mission(mission_id, status="planning")
            self.emit("mission_updated", {"mission": self.db.get_mission(mission_id)})

            if is_followup:
                plan = self._plan_followup(client, mission_id, mission["goal"], objective, directives)
            else:
                plan = self._plan_mission(client, mission_id, objective, directives)

            if self._is_cancelled(mission_id):
                return self.db.get_mission(mission_id) or mission

            recruited_ids: list[str] = []
            if self.config.auto_recruit_roles:
                for rdata in plan.get("recruit_roles") or []:
                    if not isinstance(rdata, dict) or not rdata.get("id"):
                        continue
                    role_spec = RoleSpec(
                        id=str(rdata["id"]),
                        name=str(rdata.get("name") or rdata["id"]),
                        department=str(rdata.get("department") or "Specialists"),
                        description=str(rdata.get("description") or ""),
                        emoji=str(rdata.get("emoji") or "🧩"),
                        allowed_tools=list(
                            rdata.get("allowed_tools") or ["file_actions", "memory", "use_skill", "skill_read"]
                        ),
                        system_prompt=str(rdata.get("system_prompt") or ""),
                    )
                    saved, _ = save_role(self.workspace_root, role_spec, create_backup=True)
                    recruited_ids.append(saved.id)
                    self.emit("role_recruited", {"mission_id": mission_id, "role": saved.to_dict()})

            existing_count = len(self.db.list_tasks(mission_id))
            exec_mode = str(plan.get("execution_mode") or self.config.execution_mode or "parallel")
            raw_tasks = plan.get("tasks") or []
            if not raw_tasks:
                raw_tasks = [
                    {
                        "id": f"{mission_id}_t{existing_count + 1}",
                        "role_id": directives["roles"][0] if directives["roles"] else "engineering",
                        "title": f"跟进执行：{objective[:40]}" if is_followup else "执行创始人目标",
                        "description": objective,
                        "deliverable_path": f"deliverables/{mission_id}/0{existing_count + 1}-result.md",
                        "dependencies": [],
                    }
                ]

            tasks_created: list[dict[str, Any]] = []
            for offset, item in enumerate(raw_tasks, start=1):
                seq = existing_count + offset
                tid = str(item.get("id") or f"{mission_id}_t{seq}")
                if self.db.get_task(tid) is not None:
                    tid = f"{mission_id}_t{seq}"
                rid = str(item.get("role_id") or "engineering")
                if get_role(self.workspace_root, rid) is None:
                    rid = "engineering"
                dpath = str(item.get("deliverable_path") or f"deliverables/{mission_id}/0{seq}-output.md").lstrip("./")
                deps = [str(d) for d in (item.get("dependencies") or [])]
                trec = self.db.upsert_task(
                    mission_id,
                    tid,
                    rid,
                    str(item.get("title") or f"Task {seq}"),
                    str(item.get("description") or objective),
                    deliverable_path=dpath,
                    dependencies=deps,
                    status="pending",
                )
                tasks_created.append(trec)

            self.db.update_mission(mission_id, status="executing", execution_mode=exec_mode)
            heading = f"### CEO 跟进迭代计划（`{exec_mode}`）" if is_followup else f"### CEO 执行计划（`{exec_mode}`）"
            plan_lines = [heading]
            if recruited_ids:
                plan_lines.append(f"- **动态招募专家角色**：{', '.join(f'`{r}`' for r in recruited_ids)}")
            for t in tasks_created:
                dep_str = f"（依赖 {', '.join(t['dependencies'])}）" if t["dependencies"] else ""
                plan_lines.append(f"- **{t['task_id']}** [{t['role_id']}]：{t['title']} → `./{t['deliverable_path']}`{dep_str}")
            plan_msg = self.db.add_message(
                mission_id,
                "assistant",
                "\n".join(plan_lines),
                actor="ceo",
                kind="plan",
                metadata={"tasks": tasks_created, "recruited_roles": recruited_ids, "is_followup": is_followup},
            )
            self.emit("plan_created", {"mission_id": mission_id, "tasks": tasks_created, "message": plan_msg})

            # Execute ONLY the newly planned tasks in this cycle
            self._execute_dag(client, mission_id, objective, tasks_created, exec_mode, directives)
            if self._is_cancelled(mission_id):
                return self.db.get_mission(mission_id) or mission

            # Synthesize with live streaming
            self.db.update_mission(mission_id, status="synthesizing")
            self.emit("mission_updated", {"mission": self.db.get_mission(mission_id)})
            final_report = self._synthesize_mission(client, mission_id, objective, tasks_created, is_followup=is_followup)
            synth_msg = self.db.add_message(mission_id, "assistant", final_report, actor="ceo", kind="final_report")
            self.emit("stream_end", {"mission_id": mission_id, "actor": "ceo"})
            self.emit("message", {"mission_id": mission_id, "message": synth_msg})

            # Self-Evolution
            evo_summary = mission.get("evolution_summary") or ""
            if self.config.self_evolution_mode:
                self.db.update_mission(mission_id, status="evolving")
                self.emit("mission_updated", {"mission": self.db.get_mission(mission_id)})
                new_evo = self._evolve_capabilities(client, mission_id, objective, final_report)
                if new_evo:
                    evo_summary = new_evo
                    evo_msg = self.db.add_message(
                        mission_id, "assistant", new_evo, actor="evolution", kind="evolution"
                    )
                    self.emit("evolution_completed", {"mission_id": mission_id, "summary": new_evo, "message": evo_msg})

            final_mission = self.db.update_mission(
                mission_id,
                status="completed",
                final_report=final_report,
                evolution_summary=evo_summary,
            )
            self.emit("mission_done", {"mission": final_mission})
            return final_mission or mission

        except Exception as exc:
            err_text = f"Mission error: {exc}"
            self.db.update_mission(mission_id, status="failed", final_report=err_text)
            err_msg = self.db.add_message(mission_id, "system", err_text, actor="runtime", kind="error")
            self.emit("mission_error", {"mission_id": mission_id, "error": err_text, "message": err_msg})
            return self.db.get_mission(mission_id) or mission
        finally:
            self._cancel_flags.pop(mission_id, None)

    # -- Stage 1: Planning & Follow-up Planning ------------------------------

    def _plan_mission(
        self, client: OpenAICompatClient, mission_id: str, goal: str, directives: dict[str, list[str]]
    ) -> dict[str, Any]:
        company_md = (self.workspace_root / "company.md").read_text(encoding="utf-8", errors="replace")[:2000]
        roles = [r for r in list_roles(self.workspace_root, enabled_only=True) if r.id != "ceo"]
        roles_text = "\n".join(
            f"- id={r.id} | name={r.name} | dept={r.department} | desc={r.description}" for r in roles
        )
        skill_idx = render_skill_index(self.workspace_root)
        evo_facts = self.memory.render_evolution_context()

        sys_prompt = (
            "ORGOS_STAGE:PLAN\n"
            f"AUTO_RECRUIT:{'true' if self.config.auto_recruit_roles else 'false'}\n"
            "You are the CEO & Organization Architect of OrgOS.\n"
            "Decompose the founder's goal into a minimal, high-leverage Task DAG (2 to 4 concrete tasks).\n"
            "Each task MUST produce a concrete deliverable file under `./deliverables/<mission_id>/`.\n"
            "If the goal clearly needs a specialist capability not covered by existing roles AND AUTO_RECRUIT is true, "
            "you may include new entries in `recruit_roles` (otherwise leave `recruit_roles: []`).\n"
            "Reply in the same language as the founder's goal.\n\n"
            "Return ONLY valid JSON (no markdown fence, no extra prose):\n"
            '{"recruit_roles":[],"execution_mode":"parallel","tasks":[{"id":"t1","role_id":"product","title":"...","description":"...","deliverable_path":"deliverables/<mission_id>/01-brief.md","dependencies":[]}]}\n\n'
            f"Company Charter:\n{company_md}\n\n"
            f"Existing Specialist Roles:\n{roles_text}\n\n"
            f"Available Skills (descriptions only):\n{skill_idx}\n"
            + (f"\n{evo_facts}\n" if evo_facts else "")
        )
        dir_note = ""
        if any(directives.values()):
            dir_note = f"\nExplicit founder directives (honor directly): {json.dumps(directives, ensure_ascii=False)}"
        user_prompt = f"Mission ID: {mission_id}\nFounder Goal: {goal}{dir_note}\nProduce the JSON execution plan."

        resp = client.chat(
            [{"role": "system", "content": sys_prompt}, {"role": "user", "content": user_prompt}],
            temperature=0.1,
        )
        try:
            return _extract_json_object(resp.content)
        except Exception:
            return {"recruit_roles": [], "execution_mode": "sequential", "tasks": []}

    def _plan_followup(
        self,
        client: OpenAICompatClient,
        mission_id: str,
        original_goal: str,
        followup_prompt: str,
        directives: dict[str, list[str]],
    ) -> dict[str, Any]:
        roles = [r for r in list_roles(self.workspace_root, enabled_only=True) if r.id != "ceo"]
        roles_text = "\n".join(f"- id={r.id} | name={r.name} | desc={r.description}" for r in roles)
        delivs = self.db.list_deliverables(mission_id)
        deliv_text = "\n".join(f"- ./{d['rel_path']} ({d['role_id']}): {d['summary']}" for d in delivs) or "(none)"
        next_idx = len(self.db.list_tasks(mission_id)) + 1

        sys_prompt = (
            "ORGOS_STAGE:FOLLOWUP_PLAN\n"
            "You are the CEO of OrgOS planning a targeted FOLLOW-UP iteration inside an ongoing mission.\n"
            "Plan 1 to 2 focused tasks that build on or patch the existing deliverables rather than redoing finished work.\n"
            "Return ONLY valid JSON:\n"
            '{"recruit_roles":[],"execution_mode":"sequential","tasks":[{"id":"...","role_id":"...","title":"...","description":"...","deliverable_path":"deliverables/...","dependencies":[]}]}\n\n'
            f"Available Roles:\n{roles_text}"
        )
        dir_note = f"\nDirectives: {json.dumps(directives, ensure_ascii=False)}" if any(directives.values()) else ""
        user_prompt = (
            f"Mission ID: {mission_id}\n"
            f"Next Task Index: {next_idx}\n"
            f"Original Goal: {original_goal}\n"
            f"Existing Deliverables:\n{deliv_text}\n"
            f"Follow-up Request: {followup_prompt}{dir_note}\n"
            "Produce the focused JSON follow-up plan."
        )
        resp = client.chat(
            [{"role": "system", "content": sys_prompt}, {"role": "user", "content": user_prompt}],
            temperature=0.1,
        )
        try:
            return _extract_json_object(resp.content)
        except Exception:
            return {"recruit_roles": [], "execution_mode": "sequential", "tasks": []}

    # -- Stage 3: DAG Execution ----------------------------------------------

    def _execute_dag(
        self,
        client: OpenAICompatClient,
        mission_id: str,
        goal: str,
        tasks: list[dict[str, Any]],
        exec_mode: str,
        directives: dict[str, list[str]],
    ) -> None:
        remaining = {t["task_id"]: t for t in tasks}
        max_workers = 1 if exec_mode == "sequential" else max(1, int(self.config.max_concurrent_tasks or 3))

        while remaining and not self._is_cancelled(mission_id):
            ready = [
                t
                for t in remaining.values()
                if all(dep not in remaining for dep in (t.get("dependencies") or []))
            ]
            if not ready:
                ready = [next(iter(remaining.values()))]

            if max_workers == 1 or len(ready) == 1:
                for task in ready:
                    if self._is_cancelled(mission_id):
                        break
                    self._run_specialist_task(client, mission_id, goal, task, directives)
                    remaining.pop(task["task_id"], None)
            else:
                with ThreadPoolExecutor(max_workers=min(max_workers, len(ready))) as pool:
                    futs = {
                        pool.submit(self._run_specialist_task, client, mission_id, goal, task, directives): task["task_id"]
                        for task in ready
                    }
                    for fut in as_completed(futs):
                        tid = futs[fut]
                        fut.result()
                        remaining.pop(tid, None)

    def _build_mission_snapshot(self, mission_id: str, goal: str, current_task: dict[str, Any]) -> str:
        all_tasks = self.db.list_tasks(mission_id)
        task_lines = [f"- [{t['status']}] {t['task_id']} ({t['role_id']}): {t['title']}" for t in all_tasks]
        deliverables = self.db.list_deliverables(mission_id)
        deliv_lines = [f"- ./{d['rel_path']} ({d['role_id']}): {d['summary']}" for d in deliverables]
        evo_facts = self.memory.render_evolution_context()
        parts = [
            "MISSION SNAPSHOT (externalized authoritative state, refreshed each turn):",
            f"Mission ID: {mission_id}",
            f"Current Objective: {goal}",
            f"Your Current Task: {current_task['task_id']} — {current_task['title']}",
            "All Mission Tasks:\n" + "\n".join(task_lines),
        ]
        if deliv_lines:
            parts.append("Deliverables Created So Far:\n" + "\n".join(deliv_lines))
        if evo_facts:
            parts.append(evo_facts)
        return "\n\n".join(parts)

    def _run_specialist_task(
        self,
        client: OpenAICompatClient,
        mission_id: str,
        goal: str,
        task: dict[str, Any],
        directives: dict[str, list[str]],
    ) -> None:
        tid = task["task_id"]
        role = get_role(self.workspace_root, task["role_id"]) or RoleSpec(
            id=task["role_id"], name=task["role_id"].title()
        )
        self.db.update_task(tid, status="in_progress")
        self.emit("task_updated", {"mission_id": mission_id, "task": self.db.get_task(tid)})

        def approval_cb(t_id: str, tool_name: str, summary: str, report: RiskReport) -> tuple[bool, str]:
            return self._wait_for_approval(mission_id, t_id, role.id, tool_name, summary, report)

        ctx = ToolContext(
            workspace_root=self.workspace_root,
            config=self.config,
            db=self.db,
            memory=self.memory,
            mission_id=mission_id,
            task_id=tid,
            actor=role.id,
            approval_handler=approval_cb,
            on_event=self.emit,
        )

        allowed = [t for t in role.allowed_tools if t in self.config.enabled_tools]
        tool_schemas = get_tool_schemas(allowed, include_mission_tools=True)
        skill_idx = render_skill_index(self.workspace_root, role.allowed_skills or None)

        evo_instructions = ""
        if self.config.self_evolution_mode:
            evo_instructions = (
                "\nSELF-EVOLUTION: You may create or improve skills under `./skills/<name>/skill.md` using `file_actions`, "
                "and store verified environment/tool facts in `memory` scope `evolution` so future missions reuse them."
            )

        static_sys = (
            f"Active Role: {role.emoji} {role.name} ({role.department})\n"
            f"{role.system_prompt}\n\n"
            "OPERATING RULES:\n"
            "- Write concrete, verifiable deliverables using `file_actions` inside `./deliverables/`.\n"
            "- Load skills lazily with `use_skill` only when needed.\n"
            "- Never fabricate tool outputs; cite actual files you read or wrote.\n"
            "- Reply in the same language as the founder's objective.\n"
            f"- Available skills (descriptions only):\n{skill_idx}\n"
            f"{evo_instructions}"
        )

        user_prompt = (
            f"Mission Goal: {goal}\n"
            f"Task: {task['title']}\n"
            f"Instructions: {task['description']}\n"
            f"Deliverable path: {task['deliverable_path']}\n"
        )
        for sname in directives.get("skills") or []:
            spec = get_skill(self.workspace_root, sname)
            if spec:
                ctx.loaded_skills.add(spec.name)
                user_prompt += f"\n[Explicitly requested skill `{spec.name}`]\n{spec.instructions}\n"

        messages: list[dict[str, Any]] = [
            {"role": "system", "content": static_sys},
            {"role": "user", "content": user_prompt},
        ]

        max_iters = min(int(role.max_iterations or 8), int(self.config.max_agent_iterations or 10))
        tool_count = 0
        final_text = ""

        for _ in range(max_iters):
            if self._is_cancelled(mission_id):
                self.db.update_task(tid, status="failed", output="Stopped by founder.")
                self.emit("task_updated", {"mission_id": mission_id, "task": self.db.get_task(tid)})
                return

            for s in self._drain_steering(mission_id):
                messages.append(
                    {
                        "role": "user",
                        "content": f"[Founder update received mid-mission — adjust your work accordingly]: {s}",
                    }
                )

            turn_messages = list(messages) + [
                {"role": "system", "content": self._build_mission_snapshot(mission_id, goal, task)}
            ]

            first_token = True

            def _on_specialist_token(delta: str) -> None:
                nonlocal first_token
                self.emit(
                    "stream_token",
                    {
                        "mission_id": mission_id,
                        "task_id": tid,
                        "actor": f"{role.emoji} {role.name}",
                        "kind": "task_result",
                        "delta": delta,
                        "reset": first_token,
                    },
                )
                first_token = False

            resp = client.chat(
                turn_messages,
                tools=tool_schemas,
                model=role.model or None,
                on_token=_on_specialist_token,
            )

            if resp.tool_calls:
                messages.append(
                    {
                        "role": "assistant",
                        "content": resp.content or "",
                        "tool_calls": [
                            {
                                "id": tc.id,
                                "type": "function",
                                "function": {"name": tc.name, "arguments": json.dumps(tc.arguments, ensure_ascii=False)},
                            }
                            for tc in resp.tool_calls
                        ],
                    }
                )
                for tc in resp.tool_calls:
                    tool_count += 1
                    self.emit(
                        "tool_call",
                        {
                            "mission_id": mission_id,
                            "task_id": tid,
                            "actor": role.id,
                            "tool": tc.name,
                            "args": tc.arguments,
                            "status": "running",
                        },
                    )
                    output = execute_tool(ctx, tc.name, tc.arguments)
                    self.emit(
                        "tool_call",
                        {
                            "mission_id": mission_id,
                            "task_id": tid,
                            "actor": role.id,
                            "tool": tc.name,
                            "args": tc.arguments,
                            "status": "done",
                            "output_preview": output[:500],
                        },
                    )
                    messages.append({"role": "tool", "tool_call_id": tc.id, "content": output})

                if ctx.mission_accomplished:
                    final_text = ctx.final_report or resp.content or "Task accomplished."
                    break
            else:
                final_text = resp.content.strip() or "Task completed."
                break
        else:
            final_text = final_text or f"Reached max iterations ({max_iters})."

        self.emit("stream_end", {"mission_id": mission_id, "task_id": tid, "actor": f"{role.emoji} {role.name}"})
        updated = self.db.update_task(
            tid, status="completed", output=final_text, tool_calls_count=tool_count
        )
        msg = self.db.add_message(
            mission_id,
            "assistant",
            f"**{role.emoji} {role.name}** 完成 `{task['title']}`（{tool_count} 次工具调用）：\n\n{final_text}",
            actor=role.id,
            kind="task_result",
            metadata={"task_id": tid, "tool_calls_count": tool_count, "deliverable_path": task["deliverable_path"]},
        )
        self.emit("task_updated", {"mission_id": mission_id, "task": updated, "message": msg})

    # -- Stage 5: Executive Synthesis (Streaming) ----------------------------

    def _synthesize_mission(
        self,
        client: OpenAICompatClient,
        mission_id: str,
        objective: str,
        cycle_tasks: list[dict[str, Any]],
        *,
        is_followup: bool = False,
    ) -> str:
        task_ids = {t["task_id"] for t in cycle_tasks}
        tasks = [t for t in self.db.list_tasks(mission_id) if t["task_id"] in task_ids]
        deliverables = self.db.list_deliverables(mission_id)
        results_block = "\n\n".join(
            f"### {t['task_id']} ({t['role_id']} — {t['status']}, {t['tool_calls_count']} tool calls)\n"
            f"Deliverable: `./{t['deliverable_path']}`\n{t['output']}"
            for t in tasks
        )
        deliv_block = "\n".join(f"- `./{d['rel_path']}` — {d['summary']}" for d in deliverables) or "(none)"

        sys_prompt = (
            "ORGOS_STAGE:SYNTHESIS\n"
            "You are the CEO of OrgOS. Specialist agents have finished executing their tasks.\n"
            "Synthesize and deliver a crisp, honest executive report yourself in the same language as the founder's request. "
            "Cite concrete deliverable paths, flag any gaps or rejected approvals, and state clear next actions."
        )
        label = "Founder Follow-up Request" if is_followup else "Founder Goal"
        user_prompt = (
            f"{label}: {objective}\n\n"
            f"Deliverables Produced:\n{deliv_block}\n\n"
            f"Specialist Reports:\n{results_block}"
        )

        first_token = True

        def _on_ceo_token(delta: str) -> None:
            nonlocal first_token
            self.emit(
                "stream_token",
                {
                    "mission_id": mission_id,
                    "actor": "ceo",
                    "kind": "final_report",
                    "delta": delta,
                    "reset": first_token,
                },
            )
            first_token = False

        resp = client.chat(
            [{"role": "system", "content": sys_prompt}, {"role": "user", "content": user_prompt}],
            on_token=_on_ceo_token,
        )
        return resp.content.strip()

    # -- Stage 6: Post-Mission Self-Evolution --------------------------------

    def _evolve_capabilities(
        self, client: OpenAICompatClient, mission_id: str, goal: str, final_report: str
    ) -> str:
        tasks = self.db.list_tasks(mission_id)
        deliverables = self.db.list_deliverables(mission_id)
        existing_skills = [s.name for s in list_skills(self.workspace_root)]
        sys_prompt = (
            "ORGOS_STAGE:EVOLUTION\n"
            "You are the OrgOS Self-Evolution Distiller.\n"
            "Review the completed mission and extract ONLY genuinely reusable, verified organizational upgrades:\n"
            "1. `evolution_facts`: verified environment/tool/workflow facts to persist in evolution memory.\n"
            "2. `skill_update`: optional reusable skill (name, description, tags, instructions with numbered steps) "
            "to create or upgrade under ./skills/<name>/skill.md (set to null if nothing reusable emerged).\n\n"
            "Return ONLY valid JSON:\n"
            '{"evolution_facts":[{"key":"...","content":"...","tags":["verified"]}],"skill_update":{"name":"...","description":"...","tags":["evolved"],"instructions":"# ..."}}'
        )
        user_prompt = (
            f"Mission Goal: {goal}\n"
            f"Existing skills: {existing_skills}\n"
            f"Tasks: {json.dumps([{'role': t['role_id'], 'title': t['title'], 'status': t['status']} for t in tasks], ensure_ascii=False)}\n"
            f"Deliverables: {[d['rel_path'] for d in deliverables]}\n"
            f"Executive Report:\n{final_report[:2500]}"
        )
        resp = client.chat([{"role": "system", "content": sys_prompt}, {"role": "user", "content": user_prompt}])
        try:
            data = _extract_json_object(resp.content)
        except Exception:
            return ""

        lines: list[str] = ["### 能力自演化沉淀"]
        facts_added = 0
        for fact in data.get("evolution_facts") or []:
            if not isinstance(fact, dict) or not fact.get("key") or not fact.get("content"):
                continue
            entry = self.memory.add(
                scope="evolution",
                key=str(fact["key"]),
                content=str(fact["content"]),
                tags=fact.get("tags") or ["verified"],
                mission_id=mission_id,
                self_evolution_mode=True,
            )
            facts_added += 1
            lines.append(f"- **演进记忆已沉淀**：`{entry['key']}`")

        skill_upd = data.get("skill_update")
        if isinstance(skill_upd, dict) and skill_upd.get("name") and skill_upd.get("instructions"):
            saved, backup = save_skill(
                self.workspace_root,
                name=str(skill_upd["name"]),
                description=str(skill_upd.get("description") or skill_upd["name"]),
                instructions=str(skill_upd["instructions"]),
                tags=skill_upd.get("tags") or ["evolved"],
                verified=False,
                author="orgos-evolution",
                create_backup=True,
            )
            ver = verify_skill(self.workspace_root, saved.name)
            status_label = "已验证" if ver.get("ok") else f"草稿（{'; '.join(ver.get('errors') or [])}）"
            bk_note = f"，备份 `{backup}`" if backup else ""
            lines.append(f"- **技能已演进**：`{saved.name}` v{saved.version} [{status_label}]{bk_note}")

        if facts_added == 0 and not skill_upd:
            return ""
        return "\n".join(lines)
