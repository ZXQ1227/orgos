"""Configuration loading, saving, multi-profile management, and self-evolution enforcement."""

from __future__ import annotations

import json
import os
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_TOOLS = [
    "file_actions",
    "run_shell",
    "memory",
    "use_skill",
    "skill_read",
    "recruit_role",
]


def _load_dotenv_file(dotenv_path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not dotenv_path.is_file():
        return values
    for raw_line in dotenv_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key:
            values[key] = val
    return values


def _mask_key(api_key: str) -> str:
    if not api_key:
        return ""
    tail = api_key[-4:] if len(api_key) > 8 else "****"
    return f"••••{tail}"


@dataclass
class ProviderProfile:
    id: str
    name: str
    api_base_url: str
    api_key: str = ""
    model: str = "gpt-4o-mini"

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "api_base_url": self.api_base_url,
            "model": self.model,
            "has_api_key": bool(self.api_key.strip()),
            "api_key_masked": _mask_key(self.api_key),
        }


@dataclass
class OrgOSConfig:
    api_base_url: str = "https://api.openai.com/v1"
    api_key: str = ""
    model: str = "gpt-4o-mini"
    model_catalog: list[str] = field(default_factory=lambda: ["gpt-4o-mini", "gpt-4.1-mini", "deepseek-chat"])
    profiles: list[dict[str, Any]] = field(default_factory=list)
    active_profile_id: str = ""
    company_name: str = "OrgOS"
    language: str = "zh"  # zh | en
    self_evolution_mode: bool = True
    auto_recruit_roles: bool = True
    max_concurrent_tasks: int = 3
    execution_mode: str = "parallel"  # parallel | sequential
    max_agent_iterations: int = 10
    auto_approve_levels: list[str] = field(default_factory=lambda: ["L5", "L6"])
    enabled_tools: list[str] = field(default_factory=lambda: list(DEFAULT_TOOLS))
    theme: str = "auto"  # auto | light | dark

    def enforce_self_evolution(self) -> None:
        """Guarantee core self-growth primitives remain active in self-evolution mode."""
        if self.self_evolution_mode:
            for required in ("file_actions", "memory", "use_skill", "skill_read"):
                if required not in self.enabled_tools:
                    self.enabled_tools.append(required)
        if self.auto_recruit_roles and "recruit_role" not in self.enabled_tools:
            self.enabled_tools.append("recruit_role")

    def save_profile(
        self,
        *,
        name: str,
        api_base_url: str,
        model: str,
        api_key: str | None = None,
        profile_id: str | None = None,
    ) -> dict[str, Any]:
        clean_name = name.strip() or model.strip() or "Default Profile"
        pid = (profile_id or "").strip() or f"prof_{uuid.uuid4().hex[:8]}"
        existing = next((p for p in self.profiles if p.get("id") == pid), None)
        resolved_key = self.api_key
        if api_key is not None:
            if api_key.startswith("••••") and existing:
                resolved_key = str(existing.get("api_key") or "")
            elif not api_key.startswith("••••"):
                resolved_key = api_key.strip()
        elif existing:
            resolved_key = str(existing.get("api_key") or "")

        entry = {
            "id": pid,
            "name": clean_name,
            "api_base_url": api_base_url.strip() or self.api_base_url,
            "api_key": resolved_key,
            "model": model.strip() or self.model,
        }
        if existing:
            existing.update(entry)
        else:
            self.profiles.append(entry)
        return ProviderProfile(**entry).to_public_dict()

    def apply_profile(self, profile_id: str) -> dict[str, Any]:
        target = next((p for p in self.profiles if p.get("id") == profile_id), None)
        if not target:
            raise ValueError(f"Profile '{profile_id}' not found.")
        self.api_base_url = str(target.get("api_base_url") or self.api_base_url)
        self.api_key = str(target.get("api_key") or "")
        self.model = str(target.get("model") or self.model)
        self.active_profile_id = profile_id
        if self.model and self.model not in self.model_catalog:
            self.model_catalog.insert(0, self.model)
        return ProviderProfile(**target).to_public_dict()

    def delete_profile(self, profile_id: str) -> bool:
        before = len(self.profiles)
        self.profiles = [p for p in self.profiles if p.get("id") != profile_id]
        if self.active_profile_id == profile_id:
            self.active_profile_id = ""
        return len(self.profiles) < before

    def to_public_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["has_api_key"] = bool(self.api_key.strip())
        data["api_key_masked"] = _mask_key(self.api_key)
        data.pop("api_key", None)
        data["profiles"] = [
            ProviderProfile(
                id=str(p.get("id") or ""),
                name=str(p.get("name") or ""),
                api_base_url=str(p.get("api_base_url") or ""),
                api_key=str(p.get("api_key") or ""),
                model=str(p.get("model") or ""),
            ).to_public_dict()
            for p in self.profiles
            if isinstance(p, dict)
        ]
        return data


def config_file_path(workspace_root: Path) -> Path:
    return workspace_root / ".orgos" / "config.json"


def load_config(workspace_root: Path, repo_root: Path | None = None) -> OrgOSConfig:
    cfg = OrgOSConfig()

    search_roots = [workspace_root]
    if repo_root is not None and repo_root != workspace_root:
        search_roots.append(repo_root)
    dotenv_vars: dict[str, str] = {}
    for root in reversed(search_roots):
        dotenv_vars.update(_load_dotenv_file(root / ".env"))

    def env_get(*names: str) -> str:
        for name in names:
            v = os.environ.get(name) or dotenv_vars.get(name)
            if v and v.strip():
                return v.strip()
        return ""

    base_url = env_get("ORGOS_API_BASE_URL", "OPENAI_BASE_URL", "AGENT_RUNTIME_API_BASE_URL", "PLANNER_API_BASE_URL")
    api_key = env_get("ORGOS_API_KEY", "OPENAI_API_KEY", "AGENT_RUNTIME_API_KEY", "PLANNER_API_KEY")
    model = env_get("ORGOS_MODEL", "OPENAI_MODEL", "PLANNER_MODEL")
    if base_url:
        cfg.api_base_url = base_url
    if api_key:
        cfg.api_key = api_key
    if model:
        cfg.model = model
        if model not in cfg.model_catalog:
            cfg.model_catalog.insert(0, model)

    path = config_file_path(workspace_root)
    if path.is_file():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for key in asdict(cfg).keys():
                    if key in raw and raw[key] is not None:
                        setattr(cfg, key, raw[key])
        except (OSError, json.JSONDecodeError):
            pass

    cfg.enforce_self_evolution()
    return cfg


def save_config(workspace_root: Path, cfg: OrgOSConfig) -> OrgOSConfig:
    cfg.enforce_self_evolution()
    path = config_file_path(workspace_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(asdict(cfg), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)
    return cfg
