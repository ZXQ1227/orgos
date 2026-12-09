"""Zero-dependency OpenAI-compatible LLM client (with SSE streaming & probe) + Local Demo Provider."""

from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable

from orgos.config import OrgOSConfig

TokenCallback = Callable[[str], None]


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

    def _endpoint(self, suffix: str, base_override: str | None = None) -> str:
        base = (base_override or self.config.api_base_url).rstrip("/")
        return f"{base}/{suffix.lstrip('/')}"

    def _headers(self, key_override: str | None = None) -> dict[str, str]:
        headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
        key = (self.config.api_key if key_override is None else key_override).strip()
        if key:
            headers["Authorization"] = f"Bearer {key}"
        return headers

    def fetch_models(self, *, api_base_url: str | None = None, api_key: str | None = None) -> list[str]:
        req = urllib.request.Request(
            self._endpoint("models", api_base_url),
            headers=self._headers(api_key),
            method="GET",
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            payload = json.loads(resp.read().decode("utf-8", errors="replace"))
        data = payload.get("data") or []
        return sorted(
            {str(item.get("id", "")).strip() for item in data if isinstance(item, dict) and item.get("id")}
        )

    def test_connection(
        self,
        *,
        api_base_url: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
    ) -> dict[str, Any]:
        """Verify live API connectivity and report latency + available models."""
        base = (api_base_url or self.config.api_base_url).strip()
        key = (self.config.api_key if api_key is None else api_key).strip()
        chosen_model = (model or self.config.model or "gpt-4o-mini").strip()
        t0 = time.monotonic()

        if not key and not ("localhost" in base or "127.0.0.1" in base):
            return {
                "ok": False,
                "latency_ms": 0,
                "message": "API Key 为空（当前处于本地演示模式）。请先填写 API Key 或使用本地模型地址（如 Ollama）。",
            }

        try:
            models = self.fetch_models(api_base_url=base, api_key=key)
            ms = int((time.monotonic() - t0) * 1000)
            model_matched = (chosen_model in models) if models else True
            hint = (
                f"连接成功（{ms}ms），发现 {len(models)} 个模型"
                + ("" if model_matched else f"（注意：当前模型 `{chosen_model}` 未出现在列表中）")
            )
            return {
                "ok": True,
                "latency_ms": ms,
                "model_count": len(models),
                "models": models[:60],
                "message": hint,
            }
        except Exception as models_err:
            # Fallback: try a tiny 1-token chat completion probe (some compatible endpoints omit /models)
            try:
                body = {
                    "model": chosen_model,
                    "messages": [{"role": "user", "content": "ping"}],
                    "max_tokens": 1,
                }
                req = urllib.request.Request(
                    self._endpoint("chat/completions", base),
                    data=json.dumps(body).encode("utf-8"),
                    headers=self._headers(key),
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=20) as resp:
                    _ = resp.read()
                ms = int((time.monotonic() - t0) * 1000)
                return {
                    "ok": True,
                    "latency_ms": ms,
                    "model_count": 0,
                    "models": [],
                    "message": f"Chat 接口连接成功（{ms}ms，模型 `{chosen_model}` 可用）。",
                }
            except urllib.error.HTTPError as exc:
                err_body = exc.read().decode("utf-8", errors="replace")[:300]
                return {
                    "ok": False,
                    "latency_ms": int((time.monotonic() - t0) * 1000),
                    "message": f"HTTP {exc.code}: {err_body}",
                }
            except Exception as chat_err:
                return {
                    "ok": False,
                    "latency_ms": int((time.monotonic() - t0) * 1000),
                    "message": f"连接失败：{chat_err}（/models: {models_err}）",
                }

    def chat(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        model: str | None = None,
        temperature: float = 0.2,
        on_token: TokenCallback | None = None,
    ) -> LLMResponse:
        chosen_model = (model or self.config.model or "gpt-4o-mini").strip()
        if not self.has_live_credentials:
            return LocalDemoProvider().chat(messages, tools=tools, model="local-demo", on_token=on_token)

        body: dict[str, Any] = {
            "model": chosen_model,
            "messages": messages,
            "temperature": temperature,
            "stream": bool(on_token is not None),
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
                ctype = (resp.headers.get("Content-Type") or "").lower()
                if on_token is not None and "text/event-stream" in ctype:
                    return self._read_sse_response(resp, chosen_model, on_token)
                raw = json.loads(resp.read().decode("utf-8", errors="replace"))
                parsed = self._parse_json_response(raw, chosen_model)
                if on_token is not None and parsed.content:
                    on_token(parsed.content)
                return parsed
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")[:500]
            raise RuntimeError(f"LLM API HTTP {exc.code}: {err_body}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"LLM API network error: {exc.reason}") from exc

    def _read_sse_response(self, resp: Any, chosen_model: str, on_token: TokenCallback) -> LLMResponse:
        content_parts: list[str] = []
        finish_reason = "stop"
        tc_acc: dict[int, dict[str, str]] = {}

        for raw_line in resp:
            line = raw_line.decode("utf-8", errors="replace").strip()
            if not line or not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload == "[DONE]":
                break
            try:
                chunk = json.loads(payload)
            except json.JSONDecodeError:
                continue
            choices = chunk.get("choices") or []
            if not choices:
                continue
            choice = choices[0]
            if choice.get("finish_reason"):
                finish_reason = str(choice["finish_reason"])
            delta = choice.get("delta") or {}
            text_delta = delta.get("content")
            if text_delta:
                content_parts.append(text_delta)
                on_token(text_delta)
            for tc in delta.get("tool_calls") or []:
                idx = int(tc.get("index", 0))
                slot = tc_acc.setdefault(idx, {"id": "", "name": "", "arguments": ""})
                if tc.get("id"):
                    slot["id"] = str(tc["id"])
                fn = tc.get("function") or {}
                if fn.get("name"):
                    slot["name"] += str(fn["name"])
                if fn.get("arguments"):
                    slot["arguments"] += str(fn["arguments"])

        parsed_calls: list[ToolCall] = []
        for idx in sorted(tc_acc):
            slot = tc_acc[idx]
            raw_args = slot["arguments"] or "{}"
            try:
                args = json.loads(raw_args)
            except json.JSONDecodeError:
                args = {}
            parsed_calls.append(
                ToolCall(
                    id=slot["id"] or f"call_{idx}",
                    name=slot["name"],
                    arguments=args,
                )
            )
        return LLMResponse(
            content="".join(content_parts),
            tool_calls=parsed_calls,
            finish_reason=finish_reason,
            model=chosen_model,
            mode="openai",
        )

    def _parse_json_response(self, raw: dict[str, Any], chosen_model: str) -> LLMResponse:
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


def _emit_demo_stream(text: str, on_token: TokenCallback | None) -> None:
    if not on_token or not text:
        return
    step = 24
    for i in range(0, len(text), step):
        on_token(text[i : i + step])


class LocalDemoProvider:
    """Deterministic offline provider that exercises the REAL OrgOS closed loop end-to-end."""

    def chat(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        model: str = "local-demo",
        on_token: TokenCallback | None = None,
    ) -> LLMResponse:
        sys_text = "\n".join(str(m.get("content") or "") for m in messages if m.get("role") == "system")
        user_msgs = [str(m.get("content") or "") for m in messages if m.get("role") == "user"]
        tool_msgs = [m for m in messages if m.get("role") == "tool"]
        first_user = user_msgs[0] if user_msgs else ""

        if "ORGOS_STAGE:FOLLOWUP_PLAN" in sys_text:
            return self._followup_plan_response(first_user)
        if "ORGOS_STAGE:PLAN" in sys_text:
            return self._plan_response(first_user, sys_text)
        if "ORGOS_STAGE:EVOLUTION" in sys_text:
            return self._evolution_response(first_user)
        if "ORGOS_STAGE:SYNTHESIS" in sys_text:
            resp = self._synthesis_response(first_user)
            _emit_demo_stream(resp.content, on_token)
            return resp

        resp = self._specialist_turn(sys_text, first_user, tool_msgs, tools or [])
        if resp.content and not resp.tool_calls:
            _emit_demo_stream(resp.content, on_token)
        return resp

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
                    "title": "明确目标范围、策略与验收指标",
                    "description": f"分析目标（{goal_line}），产出结构化的策略简报与验收清单。",
                    "deliverable_path": f"deliverables/{mission_id}/01-{slug}-brief.md",
                    "dependencies": [],
                },
                {
                    "id": f"{mission_id}_t2",
                    "role_id": "engineering",
                    "title": "设计最小可运行技术蓝图与验证方案",
                    "description": f"针对目标（{goal_line}）设计最小可行架构并检查工作区状态，输出技术蓝图。",
                    "deliverable_path": f"deliverables/{mission_id}/02-{slug}-blueprint.md",
                    "dependencies": [],
                },
                {
                    "id": f"{mission_id}_t3",
                    "role_id": "operations",
                    "title": "核验收敛交付物并出具质量评审",
                    "description": "检查已生成的策略简报与技术蓝图，确认完整性并记录发布就绪度。",
                    "deliverable_path": f"deliverables/{mission_id}/03-qa-review.md",
                    "dependencies": [f"{mission_id}_t1", f"{mission_id}_t2"],
                },
            ],
        }
        return LLMResponse(content=json.dumps(plan, ensure_ascii=False), model="local-demo", mode="demo")

    def _followup_plan_response(self, prompt: str) -> LLMResponse:
        m = re.search(r"Mission ID:\s*(\S+)", prompt)
        mission_id = m.group(1) if m else "m_demo"
        fm = re.search(r"Follow-up Request:\s*(.+)", prompt)
        followup = fm.group(1).strip() if fm else "Refine deliverables"
        cm = re.search(r"Next Task Index:\s*(\d+)", prompt)
        next_idx = int(cm.group(1)) if cm else 4
        deliv_m = re.search(r"- \./(deliverables/\S+)", prompt)
        existing_path = deliv_m.group(1) if deliv_m else f"deliverables/{mission_id}/0{next_idx}-followup.md"

        role_id = "engineering" if any(k in followup.lower() for k in ("code", "api", "代码", "实现", "架构")) else "product"
        plan = {
            "recruit_roles": [],
            "execution_mode": "sequential",
            "tasks": [
                {
                    "id": f"{mission_id}_t{next_idx}",
                    "role_id": role_id,
                    "title": f"跟进迭代：{followup[:40]}",
                    "description": f"基于已有交付物（./{existing_path}）响应创始人最新要求：{followup}",
                    "deliverable_path": f"deliverables/{mission_id}/0{next_idx}-iteration.md",
                    "dependencies": [],
                }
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

        if step == 0 and "use_skill" in tool_names:
            return LLMResponse(
                tool_calls=[ToolCall(id="demo_c0", name="use_skill", arguments={"skill_name": "structured-deliverable"})],
                finish_reason="tool_calls",
                model="local-demo",
                mode="demo",
            )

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

        wrote_file = any("Wrote " in str(m.get("content") or "") for m in tool_msgs)
        if not wrote_file and "file_actions" in tool_names:
            body = (
                f"# {task_title}\n\n"
                f"**负责角色**：{role_label}\n"
                f"**任务目标**：{goal}\n\n"
                "## Executive Summary\n"
                f"已完成 **{task_title}** 的第一性原理分析与可执行产出，文件已落盘至 `./{deliverable_path}`。\n\n"
                "## Key Decisions & Tradeoffs\n"
                "- 优先闭环交付可验证文件，避免过度抽象。\n"
                "- 所有组织角色、技能与演进记忆统一以 Markdown 落盘。\n"
                "- 高风险命令（L0–L4）均经确定性风险引擎分级把关。\n\n"
                "## Actionable Artifact\n"
                "| 阶段 | 负责角色 | 产出文件 | 状态 |\n"
                "|---|---|---|---|\n"
                f"| 1 | {role_label} | `./{deliverable_path}` | 已交付 |\n"
                "| 2 | Operations & QA | 验收与技能沉淀 | 就绪 |\n\n"
                "## Verification Checklist\n"
                "- [x] 交付物已写入 `./deliverables/`\n"
                "- [x] 已按 `structured-deliverable` 技能规范组织\n"
                "- [x] 可直接预览、在线编辑或继续多轮追问迭代\n"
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

        return LLMResponse(
            content=(
                f"已完成 **{task_title}**（{role_label}）。"
                f"交付物已保存至 `./{deliverable_path}` 并通过工作区核验。"
            ),
            model="local-demo",
            mode="demo",
        )

    def _synthesis_response(self, prompt: str) -> LLMResponse:
        delivs = re.findall(r"`?(\.?/?deliverables/[^\s`]+)`?", prompt)
        unique_delivs = sorted(set(d.lstrip("./") for d in delivs))
        d_lines = "\n".join(f"- `./{d}`" for d in unique_delivs) if unique_delivs else "- （详见右侧交付物面板）"
        return LLMResponse(
            content=(
                "## 执行总结报告\n\n"
                "本次任务已按计划完成各专家角色的协同执行与交付物落盘。\n\n"
                "### 已产出交付物\n"
                f"{d_lines}\n\n"
                "### 后续操作建议\n"
                "- 你可以直接在下方输入框**继续追问或要求细化某一份交付物**（同任务多轮迭代）。\n"
                "- 当前为**本地演示模式**（未配置 API Key），点击左下角 **设置** 可随时接入 OpenAI / DeepSeek / OpenRouter / Ollama 等任意兼容模型。"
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
                "description": f"从任务中沉淀的可复用工作流：{goal[:90]}",
                "tags": ["evolved", "playbook"],
                "instructions": (
                    f"# Playbook: {goal[:80]}\n\n"
                    "## 适用场景\n"
                    "处理同类跨角色目标规划与交付任务时按需加载。\n\n"
                    "## 执行步骤\n"
                    "1. 按需加载 `structured-deliverable` 并先查阅 `evolution` 记忆中的已验证事实。\n"
                    "2. 将目标拆解为策略简报、技术蓝图与质量验收三类结构化文件。\n"
                    "3. 确认所有产出均落盘于 `./deliverables/<mission_id>/` 后再做最终汇总。\n"
                ),
            },
        }
        return LLMResponse(content=json.dumps(payload, ensure_ascii=False), model="local-demo", mode="demo")
