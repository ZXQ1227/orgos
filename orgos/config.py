"""Configuration loading, saving, and self-evolution enforcement for OrgOS."""

from __future__ import annotations

import json
import os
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


@dataclass
class OrgOSConfig:
    api_base_url: str = "https://api.openai.com/v1"
    api_key: str = ""
    model: str = "gpt-4o-mini"
    model_catalog: list[str] = field(default_factory=lambda: ["gpt-4o-mini", "gpt-4.1-mini", "deepseek-chat"])
    company_name: str = "OrgOS Studio"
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

    def to_public_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["has_api_key"] = bool(self.api_key.strip())
        if self.api_key:
            tail = self.api_key[-4:] if len(self.api_key) > 8 else "****"
            data["api_key_masked"] = f"••••{tail}"
        else:
            data["api_key_masked"] = ""
        data.pop("api_key", None)
        return data


def config_file_path(workspace_root: Path) -> Path:
    return workspace_root / ".orgos" / "config.json"


def load_config(workspace_root: Path, repo_root: Path | None = None) -> OrgOSConfig:
    cfg = OrgOSConfig()

    # 1. Optional .env fallback (supports both ORGOS_* and OPENAI_* / legacy PLANNER_*)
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

    # 2. Persistent workspace config.json overrides .env defaults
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
