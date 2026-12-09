"""4-Scope Organizational & Self-Evolution Memory (session, project, company, evolution)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from orgos.workspace import parse_frontmatter, serialize_frontmatter

FILE_SCOPES = ("company", "project", "evolution")
ALL_SCOPES = ("session", "company", "project", "evolution", "all")


def safe_memory_key(raw: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", raw.strip().lower()).strip("-_")
    if not slug:
        raise ValueError("Memory key cannot be empty.")
    return slug[:64]


class MemoryStore:
    """File-backed Markdown memory for company/project/evolution + in-memory session scope."""

    def __init__(self, workspace_root: Path) -> None:
        self.workspace_root = workspace_root.resolve()
        self._session: dict[str, dict[str, dict[str, Any]]] = {}

    def _scope_dir(self, scope: str) -> Path:
        if scope not in FILE_SCOPES:
            raise ValueError(f"Unsupported file-backed memory scope: {scope}")
        d = self.workspace_root / "memory" / scope
        d.mkdir(parents=True, exist_ok=True)
        return d

    def add(
        self,
        *,
        scope: str,
        key: str,
        content: str,
        tags: list[str] | None = None,
        mission_id: str = "default",
        self_evolution_mode: bool = True,
    ) -> dict[str, Any]:
        if scope == "all":
            raise ValueError("Scope 'all' is read-only. Choose session, project, company, or evolution.")
        if scope == "evolution" and not self_evolution_mode:
            raise ValueError("Memory scope 'evolution' requires self_evolution_mode=true.")
        slug = safe_memory_key(key)
        clean_tags = [str(t).strip() for t in (tags or []) if str(t).strip()]

        if scope == "session":
            bucket = self._session.setdefault(mission_id, {})
            entry = {"scope": "session", "key": slug, "content": content.strip(), "tags": clean_tags}
            bucket[slug] = entry
            return entry

        path = self._scope_dir(scope) / f"{slug}.md"
        doc = serialize_frontmatter({"key": slug, "scope": scope, "tags": clean_tags}, content.strip())
        path.write_text(doc, encoding="utf-8")
        return {
            "scope": scope,
            "key": slug,
            "content": content.strip(),
            "tags": clean_tags,
            "path": path.relative_to(self.workspace_root).as_posix(),
        }

    def get(self, *, scope: str, key: str, mission_id: str = "default") -> dict[str, Any] | None:
        slug = safe_memory_key(key)
        scopes = ("session",) + FILE_SCOPES if scope == "all" else (scope,)
        for sc in scopes:
            if sc == "session":
                item = self._session.get(mission_id, {}).get(slug)
                if item:
                    return item
            elif sc in FILE_SCOPES:
                path = self._scope_dir(sc) / f"{slug}.md"
                if path.is_file():
                    meta, body = parse_frontmatter(path.read_text(encoding="utf-8", errors="replace"))
                    return {
                        "scope": sc,
                        "key": slug,
                        "content": body.strip(),
                        "tags": meta.get("tags") if isinstance(meta.get("tags"), list) else [],
                        "path": path.relative_to(self.workspace_root).as_posix(),
                    }
        return None

    def list_entries(self, *, scope: str = "all", mission_id: str = "default") -> list[dict[str, Any]]:
        scopes = ("session",) + FILE_SCOPES if scope == "all" else (scope,)
        results: list[dict[str, Any]] = []
        for sc in scopes:
            if sc == "session":
                for item in self._session.get(mission_id, {}).values():
                    results.append(item)
            elif sc in FILE_SCOPES:
                for path in sorted(self._scope_dir(sc).glob("*.md")):
                    if ".bak." in path.name:
                        continue
                    meta, body = parse_frontmatter(path.read_text(encoding="utf-8", errors="replace"))
                    results.append(
                        {
                            "scope": sc,
                            "key": str(meta.get("key") or path.stem),
                            "content": body.strip(),
                            "tags": meta.get("tags") if isinstance(meta.get("tags"), list) else [],
                            "path": path.relative_to(self.workspace_root).as_posix(),
                        }
                    )
        return results

    def search(self, *, query: str, scope: str = "all", mission_id: str = "default") -> list[dict[str, Any]]:
        q = query.strip().lower()
        if not q:
            return []
        tokens = [t for t in q.split() if t]
        matches: list[dict[str, Any]] = []
        for item in self.list_entries(scope=scope, mission_id=mission_id):
            hay = f"{item['key']} {' '.join(item.get('tags', []))} {item['content']}".lower()
            if q in hay or all(tok in hay for tok in tokens):
                matches.append(item)
        return matches

    def delete(self, *, scope: str, key: str, mission_id: str = "default") -> bool:
        if scope == "all":
            raise ValueError("Scope 'all' is read-only. Specify an exact scope to delete.")
        slug = safe_memory_key(key)
        if scope == "session":
            return self._session.get(mission_id, {}).pop(slug, None) is not None
        path = self._scope_dir(scope) / f"{slug}.md"
        if path.is_file():
            path.unlink()
            return True
        return False

    def render_evolution_context(self, max_chars: int = 3200) -> str:
        """Render verified cross-session facts injected automatically into every turn."""
        entries = self.list_entries(scope="evolution")
        if not entries:
            return ""
        lines = ["VERIFIED FACTS (self-evolution memory — already verified, reuse them and do not rediscover):"]
        total = len(lines[0])
        for item in entries:
            snippet = item["content"].replace("\n", " ").strip()
            line = f"- [{item['key']}]: {snippet[:360]}"
            if total + len(line) > max_chars:
                break
            lines.append(line)
            total += len(line)
        return "\n".join(lines)
