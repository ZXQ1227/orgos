"""Zero-dependency OpenAI-compatible LLM client + Built-in Local Demo Provider."""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any

from orgos.config import OrgOSConfig


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass
class LLMResponse:
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    finish_reason: str = "stop"
    model: str = ""
    mode: str = "openai"  # openai | demo


class OpenAICompatClient:
    """Minimal stdlib HTTP client for any OpenAI-compatible /chat/completions & /models API."""

    def __init__(self, config: OrgOSConfig, timeout_seconds: int = 90) -> None:
        self.config = config
        self.timeout_seconds = timeout_seconds

    @property
    def has_live_credentials(self) -> bool:
        return bool(self.config.api_key.strip()) or (
            "localhost" in self.config.api_base_url or "127.0.0.1" in self.config.api_base_url
        )

    def _endpoint(self, suffix: str) -> str:
        base = self.config.api_base_url.rstrip("/")
        return f"{base}/{suffix.lstrip('/')}"

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self.config.api_key.strip():
            headers["Authorization"] = f"Bearer {self.config.api_key.strip()}"
        return headers

    def fetch_models(self) -> list[str]:
        req = urllib.request.Request(self._endpoint("models"), headers=self._headers(), method="GET")
        with urllib.request.urlopen(req, timeout=20) as resp:
            payload = json.loads(resp.read().decode("utf-8", errors="replace"))
        data = payload.get("data") or []
        models = sorted({str(item.get("id", "")).strip() for item in data if isinstance(item, dict) and item.get("id")})
        return models

    def chat(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        model: str | None = None,
        temperature: float = 0.2,
    ) -> LLMResponse:
        chosen_model = (model or self.config.model or "gpt-4o-mini").strip()
        if not self.has_live_credentials:
            return LocalDemoProvider().chat(messages, tools=tools, model="local-demo")

        body: dict[str, Any] = {
            "model": chosen_model,
            "messages": messages,
            "temperature": temperature,
        }
        if tools:
            body["tools"] = tools
            body["tool_choice"] = "auto"

        req = urllib.request.Request(
            self._endpoint("chat/completions"),
            data=json.dumps(body).encode("utf-8"),
            headers=self._headers(),
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_seconds) as resp:
                raw = json.loads(resp.read().decode("utf-8", errors="replace"))
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")[:500]
            raise RuntimeError(f"LLM API HTTP {exc.code}: {err_body}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"LLM API network error: {exc.reason}") from exc

        choices = raw.get("choices") or []
        if not choices:
            raise RuntimeError(f"LLM API returned no choices: {str(raw)[:300]}")

        msg = choices[0].get("message") or {}
        content = msg.get("content") or ""
        finish_reason = choices[0].get("finish_reason") or "stop"
        parsed_calls: list[ToolCall] = []
        for idx, tc in enumerate(msg.get("tool_calls") or []):
            fn = tc.get("function") or {}
            raw_args = fn.get("arguments") or "{}"
            try:
                args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
            except json.JSONDecodeError:
                args = {}
            parsed_calls.append(
                ToolCall(
                    id=str(tc.get("id") or f"call_{idx}"),
                    name=str(fn.get("name") or ""),
                    arguments=args,
                )
            )
        return LLMResponse(
            content=content,
            tool_calls=parsed_calls,
            finish_reason=finish_reason,
            model=chosen_model,
            mode="openai",
        )


class LocalDemoProvider:
    """Deterministic offline provider that exercises the REAL OrgOS closed loop end-to-end."""

    def chat(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        model: str = "local-demo",
    ) -> LLMResponse:
        sys_text = "\n".join(str(m.get("content") or "") for m in messages if m.get("role") == "system")
        user_msgs = [str(m.get("content") or "") for m in messages if m.get("role") == "user"]
        tool_msgs = [m for m in messages if m.get("role") == "tool"]
        first_user = user_msgs[0] if user_msgs else ""

        # 1. CEO Planning stage
        if "ORGOS_STAGE:PLAN" in sys_text:
            return self._plan_response(first_user, sys_text)

        # 2. Post-mission Evolution stage
        if "ORGOS_STAGE:EVOLUTION" in sys_text:
            return self._evolution_response(first_user)

        # 3. CEO Synthesis stage
        if "ORGOS_STAGE:SYNTHESIS" in sys_text:
            return self._synthesis_response(first_user)

        # 4. Specialist execution turn (real tool calls!)
        return self._specialist_turn(sys_text, first_user, tool_msgs, tools or [])

    def _plan_response(self, goal_prompt: str, sys_text: str) -> LLMResponse:
        m = re.search(r"Mission ID:\s*(\S+)", goal_prompt)
        mission_id = m.group(1) if m else "m_demo"
        goal_line = ""
        gm = re.search(r"Founder Goal:\s*(.+)", goal_prompt)
        if gm:
            goal_line = gm.group(1).strip()

        slug = re.sub(r"[^a-zA-Z0-9]+", "-", goal_line.lower()).strip("-")[:24] or "initiative"
        need_recruit = any(k in goal_line.lower() for k in ("growth", "marketing", "seo", "增长", "营销", "调研"))
        recruit_roles = []
        extra_role_id = "product"
        if need_recruit and "AUTO_RECRUIT:true" in sys_text:
            extra_role_id = "growth-strategist"
            recruit_roles.append(
                {
                    "id": extra_role_id,
                    "name": "Growth & Market Strategist",
                    "department": "Growth",
                    "emoji": "📈",
                    "description": "Designs acquisition loops, competitive positioning, and launch metrics.",
                    "allowed_tools": ["file_actions", "memory", "use_skill", "skill_read"],
                    "system_prompt": (
                        "You are the Growth & Market Strategist. Produce concise positioning, channel hypotheses, "
                        "and measurable launch KPIs inside `./deliverables/`."
                    ),
                }
            )

        plan = {
            "recruit_roles": recruit_roles,
            "execution_mode": "parallel",
            "tasks": [
                {
                    "id": f"{mission_id}_t1",
                    "role_id": extra_role_id,
                    "title": "Define scope, strategy & success metrics",
                    "description": f"Analyze the founder goal ({goal_line}) and write a crisp brief with acceptance criteria.",
                    "deliverable_path": f"deliverables/{mission_id}/01-{slug}-brief.md",
                    "dependencies": [],
                },
                {
                    "id": f"{mission_id}_t2",
                    "role_id": "engineering",
                    "title": "Build minimal runnable blueprint & checks",
                    "description": (
                        f"Design the minimal technical implementation for ({goal_line}), inspect the workspace, "
                        "and write a concrete architecture & verification artifact."
                    ),
                    "deliverable_path": f"deliverables/{mission_id}/02-{slug}-blueprint.md",
                    "dependencies": [],
                },
                {
                    "id": f"{mission_id}_t3",
                    "role_id": "operations",
                    "title": "Audit deliverables & sign off quality",
                    "description": "Inspect the produced brief and blueprint, check completeness, and record release readiness.",
                    "deliverable_path": f"deliverables/{mission_id}/03-qa-review.md",
                    "dependencies": [f"{mission_id}_t1", f"{mission_id}_t2"],
                },
            ],
        }
        return LLMResponse(content=json.dumps(plan, ensure_ascii=False), model="local-demo", mode="demo")

    def _specialist_turn(
        self,
        sys_text: str,
        first_user: str,
        tool_msgs: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> LLMResponse:
        tool_names = {t["function"]["name"] for t in tools if "function" in t}
        step = len(tool_msgs)
        dm = re.search(r"Deliverable path:\s*(\S+)", first_user)
        deliverable_path = dm.group(1).strip() if dm else "deliverables/output.md"
        tm = re.search(r"Task:\s*(.+)", first_user)
        task_title = tm.group(1).strip() if tm else "Execute assigned task"
        gm = re.search(r"Mission Goal:\s*(.+)", first_user)
        goal = gm.group(1).strip() if gm else "Deliver goal"
        role_match = re.search(r"Active Role:\s*(.+)", sys_text)
        role_label = role_match.group(1).strip() if role_match else "Specialist"

        steering = [
            str(m.get("content") or "")
            for m in tool_msgs
            if "Founder update received" in str(m.get("content") or "")
        ]

        # Step 0: Load structured-deliverable skill on demand
        if step == 0 and "use_skill" in tool_names:
            return LLMResponse(
                tool_calls=[ToolCall(id="demo_c0", name="use_skill", arguments={"skill_name": "structured-deliverable"})],
                finish_reason="tool_calls",
                model="local-demo",
                mode="demo",
            )

        # Step 1: Run a quick workspace check (or risky shell check if goal explicitly tests approval!)
        if step == 1 and "run_shell" in tool_names:
            if any(k in goal.lower() for k in ("approval", "risk", "rm ", "审批", "风控")):
                cmd = "rm -f ./deliverables/.demo_temp_probe && ls -la ."
            else:
                cmd = "ls -la ./deliverables"
            return LLMResponse(
                tool_calls=[ToolCall(id="demo_c1", name="run_shell", arguments={"command": cmd})],
                finish_reason="tool_calls",
                model="local-demo",
                mode="demo",
            )

        # Step 2 (or step 1 if no run_shell): Write real structured deliverable file
        wrote_file = any("Wrote " in str(m.get("content") or "") for m in tool_msgs)
        if not wrote_file and "file_actions" in tool_names:
            steering_note = f"\n\n## Incorporated Mid-Turn Steering\n- {'; '.join(steering)}\n" if steering else ""
            body = (
                f"# {task_title}\n\n"
                f"**Role**: {role_label}\n"
                f"**Mission Goal**: {goal}\n\n"
                "## Executive Summary\n"
                f"Completed first-principles analysis and concrete execution for **{task_title}** in alignment with the mission goal.\n\n"
                "## Key Decisions & Tradeoffs\n"
                "- Prioritized minimum viable closed-loop delivery over speculative abstraction.\n"
                "- Persisted all state as inspectable Markdown artifacts inside the company workspace.\n"
                "- Applied deterministic L0-L6 risk gates for shell execution.\n\n"
                "## Actionable Artifact\n"
                "| Step | Owner | Output | Status |\n"
                "|---|---|---|---|\n"
                f"| 1 | {role_label} | `./{deliverable_path}` | Delivered |\n"
                "| 2 | Operations & QA | Verification & Skill Evolution | Ready |\n"
                f"{steering_note}\n"
                "## Verification Checklist\n"
                "- [x] Deliverable written inside `./deliverables/`\n"
                "- [x] Structured against `structured-deliverable` skill\n"
                "- [x] Ready for executive synthesis and post-mission capability evolution\n"
            )
            return LLMResponse(
                tool_calls=[
                    ToolCall(
                        id="demo_c2",
                        name="file_actions",
                        arguments={"action": "write", "path": f"./{deliverable_path}", "content": body},
                    )
                ],
                finish_reason="tool_calls",
                model="local-demo",
                mode="demo",
            )

        # Step 3: Finish cleanly
        return LLMResponse(
            content=(
                f"Completed **{task_title}** as {role_label}. "
                f"Deliverable saved to `./{deliverable_path}` and verified against workspace state."
            ),
            model="local-demo",
            mode="demo",
        )

    def _synthesis_response(self, prompt: str) -> LLMResponse:
        delivs = re.findall(r"`?(\.?/?deliverables/[^\s`]+)`?", prompt)
        unique_delivs = sorted(set(d.lstrip("./") for d in delivs))
        d_lines = "\n".join(f"- `./{d}`" for d in unique_delivs) if unique_delivs else "- (see workspace deliverables)"
        return LLMResponse(
            content=(
                "## Executive Report\n\n"
                "The mission has completed end-to-end across the assigned company roles.\n\n"
                "### Delivered Artifacts\n"
                f"{d_lines}\n\n"
                "### Operational Summary\n"
                "- Organization planning, specialist execution, risk-gated tool calls, and deliverable verification succeeded.\n"
                "- Running in **Local Demo Mode** (no live LLM API key configured yet). Open **Settings** to connect any OpenAI-compatible model (OpenAI, DeepSeek, OpenRouter, Ollama, vLLM) for full generative intelligence."
            ),
            model="local-demo",
            mode="demo",
        )

    def _evolution_response(self, prompt: str) -> LLMResponse:
        gm = re.search(r"Mission Goal:\s*(.+)", prompt)
        goal = gm.group(1).strip() if gm else "mission execution"
        slug = re.sub(r"[^a-zA-Z0-9]+", "-", goal.lower()).strip("-")[:28] or "mission-playbook"
        payload = {
            "evolution_facts": [
                {
                    "key": "workspace-deliverables-convention",
                    "content": "Structured deliverables are stored under ./deliverables/<mission_id>/ and verified against the structured-deliverable skill.",
                    "tags": ["workflow", "verified"],
                }
            ],
            "skill_update": {
                "name": f"playbook-{slug}"[:48],
                "description": f"Reusable checklist distilled from executing: {goal[:90]}",
                "tags": ["evolved", "playbook"],
                "instructions": (
                    f"# Playbook: {goal[:80]}\n\n"
                    "## When to Use\n"
                    "Trigger this skill when running similar cross-functional delivery missions.\n\n"
                    "## Steps\n"
                    "1. Load `structured-deliverable` and review verified facts in `evolution` memory.\n"
                    "2. Split execution into Strategy/Brief, Technical Blueprint, and QA Review deliverables.\n"
                    "3. Verify every output file exists under `./deliverables/<mission_id>/` before executive sign-off.\n"
                ),
            },
        }
        return LLMResponse(content=json.dumps(payload, ensure_ascii=False), model="local-demo", mode="demo")
