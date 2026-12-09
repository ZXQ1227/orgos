"""Single-file SQLite persistence for OrgOS missions, tasks, approvals, deliverables & audit."""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


SCHEMA_SQL = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS missions (
    mission_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    goal TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'planning',
    execution_mode TEXT NOT NULL DEFAULT 'parallel',
    episodic_summary TEXT NOT NULL DEFAULT '',
    final_report TEXT NOT NULL DEFAULT '',
    evolution_summary TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tasks (
    task_id TEXT PRIMARY KEY,
    mission_id TEXT NOT NULL,
    role_id TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    deliverable_path TEXT NOT NULL DEFAULT '',
    dependencies_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'pending',
    output TEXT NOT NULL DEFAULT '',
    tool_calls_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    completed_at TEXT,
    FOREIGN KEY (mission_id) REFERENCES missions(mission_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_tasks_mission ON tasks(mission_id, status);

CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    mission_id TEXT NOT NULL,
    role TEXT NOT NULL,
    actor TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL DEFAULT 'chat',
    content TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    FOREIGN KEY (mission_id) REFERENCES missions(mission_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_messages_mission ON messages(mission_id, id);

CREATE TABLE IF NOT EXISTS approvals (
    approval_id TEXT PRIMARY KEY,
    mission_id TEXT NOT NULL,
    task_id TEXT NOT NULL DEFAULT '',
    actor TEXT NOT NULL,
    tool_name TEXT NOT NULL,
    action_summary TEXT NOT NULL,
    risk_level TEXT NOT NULL,
    risk_score INTEGER NOT NULL,
    risk_report_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    decision_note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    resolved_at TEXT,
    FOREIGN KEY (mission_id) REFERENCES missions(mission_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_approvals_mission ON approvals(mission_id, status);

CREATE TABLE IF NOT EXISTS deliverables (
    deliverable_id TEXT PRIMARY KEY,
    mission_id TEXT NOT NULL,
    task_id TEXT NOT NULL DEFAULT '',
    role_id TEXT NOT NULL DEFAULT '',
    rel_path TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    FOREIGN KEY (mission_id) REFERENCES missions(mission_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    mission_id TEXT NOT NULL DEFAULT '',
    actor TEXT NOT NULL,
    event_type TEXT NOT NULL,
    detail_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
"""


class OrgOSDB:
    """Thread-safe lightweight SQLite store."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.executescript(SCHEMA_SQL)
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # -- Missions ------------------------------------------------------------

    def create_mission(self, goal: str, title: str | None = None, execution_mode: str = "parallel") -> dict[str, Any]:
        mission_id = f"m_{uuid.uuid4().hex[:10]}"
        now = utc_now()
        clean_title = (title or goal.strip().splitlines()[0][:64]).strip() or "Untitled Mission"
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO missions (mission_id, title, goal, status, execution_mode, created_at, updated_at)
                VALUES (?, ?, ?, 'planning', ?, ?, ?)
                """,
                (mission_id, clean_title, goal, execution_mode, now, now),
            )
            self._conn.commit()
        return self.get_mission(mission_id)  # type: ignore[return-value]

    def get_mission(self, mission_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM missions WHERE mission_id = ?", (mission_id,)).fetchone()
            return dict(row) if row else None

    def list_missions(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM missions ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
            return [dict(r) for r in rows]

    def update_mission(self, mission_id: str, **fields: Any) -> dict[str, Any] | None:
        if not fields:
            return self.get_mission(mission_id)
        allowed = {"title", "status", "execution_mode", "episodic_summary", "final_report", "evolution_summary"}
        updates = {k: v for k, v in fields.items() if k in allowed}
        updates["updated_at"] = utc_now()
        cols = ", ".join(f"{k} = ?" for k in updates)
        params = list(updates.values()) + [mission_id]
        with self._lock:
            self._conn.execute(f"UPDATE missions SET {cols} WHERE mission_id = ?", params)
            self._conn.commit()
        return self.get_mission(mission_id)

    def delete_mission(self, mission_id: str) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM missions WHERE mission_id = ?", (mission_id,))
            self._conn.commit()
            return cur.rowcount > 0

    # -- Tasks ---------------------------------------------------------------

    def upsert_task(
        self,
        mission_id: str,
        task_id: str,
        role_id: str,
        title: str,
        description: str,
        *,
        deliverable_path: str = "",
        dependencies: list[str] | None = None,
        status: str = "pending",
    ) -> dict[str, Any]:
        now = utc_now()
        deps_json = json.dumps(dependencies or [], ensure_ascii=False)
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO tasks (task_id, mission_id, role_id, title, description, deliverable_path, dependencies_json, status, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(task_id) DO UPDATE SET
                    role_id = excluded.role_id,
                    title = excluded.title,
                    description = excluded.description,
                    deliverable_path = excluded.deliverable_path,
                    dependencies_json = excluded.dependencies_json,
                    status = excluded.status,
                    updated_at = excluded.updated_at
                """,
                (task_id, mission_id, role_id, title, description, deliverable_path, deps_json, status, now, now),
            )
            self._conn.commit()
        return self.get_task(task_id)  # type: ignore[return-value]

    def get_task(self, task_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM tasks WHERE task_id = ?", (task_id,)).fetchone()
            if not row:
                return None
            d = dict(row)
            d["dependencies"] = json.loads(d.pop("dependencies_json", "[]") or "[]")
            return d

    def list_tasks(self, mission_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM tasks WHERE mission_id = ? ORDER BY created_at ASC, task_id ASC",
                (mission_id,),
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["dependencies"] = json.loads(d.pop("dependencies_json", "[]") or "[]")
                out.append(d)
            return out

    def update_task(self, task_id: str, **fields: Any) -> dict[str, Any] | None:
        allowed = {"status", "output", "tool_calls_count", "title", "description", "deliverable_path"}
        updates = {k: v for k, v in fields.items() if k in allowed}
        updates["updated_at"] = utc_now()
        if updates.get("status") == "completed":
            updates["completed_at"] = updates["updated_at"]
        cols = ", ".join(f"{k} = ?" for k in updates)
        params = list(updates.values()) + [task_id]
        with self._lock:
            self._conn.execute(f"UPDATE tasks SET {cols} WHERE task_id = ?", params)
            self._conn.commit()
        return self.get_task(task_id)

    # -- Messages ------------------------------------------------------------

    def add_message(
        self,
        mission_id: str,
        role: str,
        content: str,
        *,
        actor: str = "",
        kind: str = "chat",
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        now = utc_now()
        meta_json = json.dumps(metadata or {}, ensure_ascii=False)
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO messages (mission_id, role, actor, kind, content, metadata_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (mission_id, role, actor, kind, content, meta_json, now),
            )
            self._conn.commit()
            msg_id = cur.lastrowid
        return {
            "id": msg_id,
            "mission_id": mission_id,
            "role": role,
            "actor": actor,
            "kind": kind,
            "content": content,
            "metadata": metadata or {},
            "created_at": now,
        }

    def list_messages(self, mission_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM messages WHERE mission_id = ? ORDER BY id ASC", (mission_id,)
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["metadata"] = json.loads(d.pop("metadata_json", "{}") or "{}")
                out.append(d)
            return out

    # -- Approvals -----------------------------------------------------------

    def create_approval(
        self,
        mission_id: str,
        task_id: str,
        actor: str,
        tool_name: str,
        action_summary: str,
        risk_report: dict[str, Any],
    ) -> dict[str, Any]:
        approval_id = f"apr_{uuid.uuid4().hex[:10]}"
        now = utc_now()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO approvals (
                    approval_id, mission_id, task_id, actor, tool_name, action_summary,
                    risk_level, risk_score, risk_report_json, status, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)
                """,
                (
                    approval_id,
                    mission_id,
                    task_id,
                    actor,
                    tool_name,
                    action_summary,
                    str(risk_report.get("risk_level", "L3")),
                    int(risk_report.get("risk_score", 50)),
                    json.dumps(risk_report, ensure_ascii=False),
                    now,
                ),
            )
            self._conn.commit()
        return self.get_approval(approval_id)  # type: ignore[return-value]

    def get_approval(self, approval_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM approvals WHERE approval_id = ?", (approval_id,)
            ).fetchone()
            if not row:
                return None
            d = dict(row)
            d["risk_report"] = json.loads(d.pop("risk_report_json", "{}") or "{}")
            return d

    def resolve_approval(self, approval_id: str, approved: bool, note: str = "") -> dict[str, Any] | None:
        status = "approved" if approved else "rejected"
        now = utc_now()
        with self._lock:
            self._conn.execute(
                """
                UPDATE approvals SET status = ?, decision_note = ?, resolved_at = ?
                WHERE approval_id = ? AND status = 'pending'
                """,
                (status, note, now, approval_id),
            )
            self._conn.commit()
        return self.get_approval(approval_id)

    def list_approvals(self, mission_id: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            if mission_id:
                rows = self._conn.execute(
                    "SELECT * FROM approvals WHERE mission_id = ? ORDER BY created_at DESC", (mission_id,)
                ).fetchall()
            else:
                rows = self._conn.execute("SELECT * FROM approvals ORDER BY created_at DESC LIMIT 100").fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["risk_report"] = json.loads(d.pop("risk_report_json", "{}") or "{}")
                out.append(d)
            return out

    # -- Deliverables --------------------------------------------------------

    def record_deliverable(
        self, mission_id: str, rel_path: str, *, task_id: str = "", role_id: str = "", summary: str = ""
    ) -> dict[str, Any]:
        now = utc_now()
        with self._lock:
            existing = self._conn.execute(
                "SELECT deliverable_id FROM deliverables WHERE mission_id = ? AND rel_path = ?",
                (mission_id, rel_path),
            ).fetchone()
            if existing:
                self._conn.execute(
                    "UPDATE deliverables SET summary = ?, role_id = ?, task_id = ? WHERE deliverable_id = ?",
                    (summary, role_id, task_id, existing["deliverable_id"]),
                )
                self._conn.commit()
                did = existing["deliverable_id"]
            else:
                did = f"del_{uuid.uuid4().hex[:10]}"
                self._conn.execute(
                    """
                    INSERT INTO deliverables (deliverable_id, mission_id, task_id, role_id, rel_path, summary, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (did, mission_id, task_id, role_id, rel_path, summary, now),
                )
                self._conn.commit()
        return {
            "deliverable_id": did,
            "mission_id": mission_id,
            "task_id": task_id,
            "role_id": role_id,
            "rel_path": rel_path,
            "summary": summary,
            "created_at": now,
        }

    def list_deliverables(self, mission_id: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            if mission_id:
                rows = self._conn.execute(
                    "SELECT * FROM deliverables WHERE mission_id = ? ORDER BY created_at ASC", (mission_id,)
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM deliverables ORDER BY created_at DESC LIMIT 100"
                ).fetchall()
            return [dict(r) for r in rows]

    # -- Audit ---------------------------------------------------------------

    def log_audit(self, actor: str, event_type: str, detail: dict[str, Any], mission_id: str = "") -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO audit_log (mission_id, actor, event_type, detail_json, created_at) VALUES (?, ?, ?, ?, ?)",
                (mission_id, actor, event_type, json.dumps(detail, ensure_ascii=False), utc_now()),
            )
            self._conn.commit()

    def list_audit(self, mission_id: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock:
            if mission_id:
                rows = self._conn.execute(
                    "SELECT * FROM audit_log WHERE mission_id = ? ORDER BY id DESC LIMIT ?", (mission_id, limit)
                ).fetchall()
            else:
                rows = self._conn.execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["detail"] = json.loads(d.pop("detail_json", "{}") or "{}")
                out.append(d)
            return out
