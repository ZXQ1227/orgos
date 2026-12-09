"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Icon } from "../../components/icon";
import { OrganizationSwitcher } from "../../components/organization-switcher";
import { Notices, PageHeader } from "../../components/page-parts";
import { useReasonDialog } from "../../components/reason-dialog";
import { SideDrawer } from "../../components/side-drawer";
import { StatusBadge } from "../../components/status-badge";
import { WorkbenchShell } from "../../components/workbench-shell";
import { apiJson, errorMessage, postJson } from "../../lib/api";
import { readQueryParam, useOrganizations } from "../../lib/use-organizations";

type Agent = { id: string; display_name: string; status: string };
type Run = { id: string; task_id: string; agent_id: string; status: string; risk_level: string };
type Tool = {
  code: string;
  name: string;
  description: string;
  version: string;
  risk_level: string;
  requires_approval: boolean;
  execution_mode: string;
  side_effect_mode: string;
  input_schema: Record<string, unknown>;
  enabled: boolean;
};
type Grant = { id: string; tool_code: string; enabled: boolean; reason: string };
type Call = {
  id: string;
  tool_code: string;
  status: string;
  risk_level: string;
  requires_approval: boolean;
  input_json: Record<string, unknown>;
  result_json?: Record<string, unknown> | null;
  error_message?: string | null;
  approval_reason?: string | null;
  created_at: string;
};

const statusLabel: Record<string, string> = {
  awaiting_approval: "待审批",
  queued: "排队中",
  running: "执行中",
  completed: "已完成",
  failed: "失败",
  unknown_outcome: "结果待核实",
  rejected: "已拒绝",
  cancelled: "已取消",
};

export default function ToolConsole() {
  const router = useRouter();
  const { organizations, orgId, setOrgId, loading: orgsLoading, error: orgsError } = useOrganizations();
  const { open: openDialog, dialog } = useReasonDialog();
  const loadSeq = useRef(0);

  const [agents, setAgents] = useState<Agent[]>([]);
  const [runs, setRuns] = useState<Run[]>([]);
  const [tools, setTools] = useState<Tool[]>([]);
  const [grants, setGrants] = useState<Grant[]>([]);
  const [calls, setCalls] = useState<Call[]>([]);
  const [agentId, setAgentId] = useState("");
  const [runId, setRunId] = useState("");
  const [selectedToolCode, setSelectedToolCode] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => {
    const recoveryCaseId = readQueryParam("recoveryCaseId");
    if (recoveryCaseId) {
      const params = new URLSearchParams({ tab: "recovery", recoveryCaseId });
      const requestedOrg = readQueryParam("orgId");
      if (requestedOrg) params.set("orgId", requestedOrg);
      router.replace(`/execution?${params}`);
    }
  }, [router]);

  const refresh = useCallback(async (id: string) => {
    if (!id) return;
    const seq = ++loadSeq.current;
    const [a, r, t] = await Promise.all([
      apiJson<Agent[]>(`/organizations/${id}/agents`),
      apiJson<Run[]>(`/organizations/${id}/execution-runs?limit=200`),
      apiJson<Tool[]>(`/organizations/${id}/tool-registry`),
    ]);
    if (seq !== loadSeq.current) return;
    setAgents(a);
    setRuns(r);
    setTools(t);
    setAgentId((current) => (current && a.some((x) => x.id === current) ? current : (a[0]?.id || "")));
    setRunId((current) => {
      if (current && r.some((x) => x.id === current)) return current;
      const requestedRun = readQueryParam("runId");
      if (requestedRun && r.some((x) => x.id === requestedRun)) return requestedRun;
      return r.find((x) => x.status === "running")?.id || "";
    });
  }, []);

  useEffect(() => {
    setAgents([]);
    setRuns([]);
    setTools([]);
    setGrants([]);
    setCalls([]);
    setAgentId("");
    setRunId("");
    setSelectedToolCode("");
    setError("");
    setNotice("");
    if (!orgId) {
      setLoading(false);
      return;
    }
    setLoading(true);
    let active = true;
    const load = () => refresh(orgId).catch((cause) => { if (active) setError(errorMessage(cause, "工具数据加载失败")); });
    void load().finally(() => { if (active) setLoading(false); });
    const timer = window.setInterval(load, 10000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [orgId, refresh]);

  useEffect(() => {
    if (!orgId || !agentId) {
      setGrants([]);
      return;
    }
    let active = true;
    apiJson<Grant[]>(`/organizations/${orgId}/agents/${agentId}/tool-grants`)
      .then((rows) => { if (active) setGrants(rows); })
      .catch((cause) => { if (active) setError(errorMessage(cause, "授权记录读取失败")); });
    return () => { active = false; };
  }, [orgId, agentId]);

  useEffect(() => {
    if (!orgId || !runId) {
      setCalls([]);
      return;
    }
    let active = true;
    const load = () =>
      apiJson<Call[]>(`/organizations/${orgId}/execution-runs/${runId}/tool-calls`)
        .then((rows) => { if (active) setCalls(rows); })
        .catch((cause) => { if (active) setError(errorMessage(cause, "调用记录读取失败")); });
    void load();
    const timer = window.setInterval(load, 3000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [orgId, runId]);

  const grantMap = useMemo(() => new Map(grants.map((g) => [g.tool_code, g])), [grants]);
  const selectedRun = runs.find((r) => r.id === runId);
  const selectedAgent = agents.find((a) => a.id === agentId);
  const selectedTool = tools.find((t) => t.code === selectedToolCode) || null;
  const selectedToolCalls = useMemo(
    () => (selectedTool ? calls.filter((c) => c.tool_code === selectedTool.code) : []),
    [calls, selectedTool],
  );

  async function reloadAfterMutation(message: string) {
    setBusy(true);
    try {
      await refresh(orgId);
      if (agentId) setGrants(await apiJson<Grant[]>(`/organizations/${orgId}/agents/${agentId}/tool-grants`));
      if (runId) setCalls(await apiJson<Call[]>(`/organizations/${orgId}/execution-runs/${runId}/tool-calls`));
      setNotice(message);
    } finally {
      setBusy(false);
    }
  }

  function requestToggleTool(tool: Tool) {
    openDialog({
      title: tool.enabled ? `停用工具 · ${tool.name}` : `启用工具 · ${tool.name}`,
      description: `工具编码 ${tool.code} (v${tool.version})。需要具备 tool.registry.manage 权限的身份令牌。`,
      confirmLabel: tool.enabled ? "确认停用" : "确认启用",
      tone: tool.enabled ? "danger" : "primary",
      reasonLabel: tool.enabled ? "停用原因（必填）" : "启用原因（必填）",
      defaultReason: "人工审核后调整工具注册状态",
      onConfirm: async ({ reason }) => {
        await postJson(`/organizations/${orgId}/tool-registry/${tool.code}/enabled`, { enabled: !tool.enabled, reason }, "PUT");
        await reloadAfterMutation(tool.enabled ? "工具已停用" : "工具已启用");
      },
    });
  }

  function requestToggleGrant(tool: Tool) {
    const enabled = !(grantMap.get(tool.code)?.enabled || false);
    openDialog({
      title: enabled ? `授权工具 · ${tool.name}` : `撤销授权 · ${tool.name}`,
      description: `目标 Agent：${selectedAgent?.display_name || agentId}。授权为组织级显式 Grant，不随岗位变化自动继承。`,
      confirmLabel: enabled ? "确认授权" : "确认撤销",
      tone: enabled ? "primary" : "danger",
      reasonLabel: enabled ? "授权原因（必填）" : "撤销原因（必填）",
      defaultReason: "仅授权当前 Agent 完成本项目所需能力",
      onConfirm: async ({ reason }) => {
        await postJson(`/organizations/${orgId}/agents/${agentId}/tool-grants`, { tool_code: tool.code, enabled, reason });
        await reloadAfterMutation(enabled ? "Agent 工具授权已更新" : "Agent 工具授权已撤销");
      },
    });
  }

  function requestDebugCall(tool: Tool) {
    if (!runId) {
      setError("请先选择一个正在执行的 Run");
      return;
    }
    const example = tool.code === "calculator" ? { expression: "(125 + 75) * 1.08" } : { code: "print('Hello from OrgOS sandbox')" };
    openDialog({
      title: `调试调用 · ${tool.name}`,
      description: `将作为 Run ${runId.slice(0, 8)} 的一次受控 ToolCall 提交至服务端工具运行时，仍受授权、风险审批和契约校验约束。`,
      confirmLabel: "提交工具调用",
      hideReason: true,
      json: {
        label: "输入参数 JSON",
        defaultValue: JSON.stringify(example, null, 2),
        hint: "须满足该工具的 input_schema",
      },
      onConfirm: async ({ json }) => {
        await postJson(`/organizations/${orgId}/execution-runs/${runId}/tool-calls`, {
          tool_code: tool.code,
          input: json || {},
          idempotency_key: crypto.randomUUID(),
        });
        await reloadAfterMutation("工具调用已提交");
      },
    });
  }

  function requestCallApproval(call: Call, approved: boolean) {
    openDialog({
      title: approved ? `批准工具调用 · ${call.tool_code}` : `拒绝工具调用 · ${call.tool_code}`,
      description: `Call ${call.id.slice(0, 8)} · 风险等级 ${call.risk_level}。高风险审批需具备 tool.approve.high 权限。`,
      confirmLabel: approved ? "确认批准" : "确认拒绝",
      tone: approved ? "primary" : "danger",
      reasonLabel: approved ? "批准原因（必填）" : "拒绝原因（必填）",
      defaultReason: "已检查工具参数与执行范围",
      onConfirm: async ({ reason }) => {
        await postJson(`/organizations/${orgId}/tool-calls/${call.id}/approval`, { approved, reason });
        await reloadAfterMutation(approved ? "工具调用已批准" : "工具调用已拒绝");
      },
    });
  }

  if (orgsLoading || (loading && !tools.length)) return <main className="loading">正在加载工具与授权…</main>;
  if (!organizations.length) {
    return (
      <main className="onboarding">
        <img src="/orgos-logo.png" alt="OrgOS" className="onboarding-logo" />
        <h1>请先创建公司</h1>
        <Link href="/">返回 OrgOS</Link>
      </main>
    );
  }

  return (
    <WorkbenchShell
      activePath="/tools"
      workspaceSwitcher={<OrganizationSwitcher organizations={organizations} value={orgId} onChange={setOrgId} ariaLabel="切换公司" />}
      headerActions={
        <button type="button" className="icon-button" title="刷新数据" aria-label="刷新数据" onClick={() => void refresh(orgId)}>
          <Icon name="refresh" size={15} />
        </button>
      }
    >
      <main className="content">
        <PageHeader
          eyebrow="AGENT TOOL RUNTIME"
          title="工具与授权"
          detail="点击任意工具打开侧边抽屉查看 Schema、启停配置与 Agent 授权；异常恢复在「执行」页处理。"
          actions={<Link className="secondary-button compact" href={`/execution?orgId=${encodeURIComponent(orgId)}&tab=recovery`}>查看异常恢复 →</Link>}
        />

        <Notices error={error || orgsError} notice={notice} onClearError={() => setError("")} onClearNotice={() => setNotice("")} />

        <div className="runtime-banner danger">
          <strong>安全边界提醒</strong>
          <span>
            工具注册表写操作、Agent 授权与审批使用顶栏「API 身份」中的短时签名 Bearer Token。Python 沙箱默认关闭，容器隔离不等于能抵御恶意代码的强安全边界，仅限本地可信环境运行。
          </span>
        </div>

        <section className="panel-card">
          <div className="panel-heading">
            <div><h2>上下文选择</h2><p>授权是组织级显式 Grant，不因 Agent 角色变化自动继承</p></div>
          </div>
          <div className="tool-selectors">
            <label>
              选择 Agent
              <select value={agentId} onChange={(e) => setAgentId(e.target.value)}>
                {agents.map((a) => <option key={a.id} value={a.id}>{a.display_name} · {a.status}</option>)}
              </select>
            </label>
            <label>
              关联执行 Run（用于查看调用与调试）
              <select value={runId} onChange={(e) => setRunId(e.target.value)}>
                <option value="">选择 Run</option>
                {runs.map((r) => <option key={r.id} value={r.id}>{r.id.slice(0, 8)} · {statusLabel[r.status] || r.status}</option>)}
              </select>
            </label>
          </div>
          <div className="runtime-note">手动调试调用要求所选 Run 处于 running 状态且当前 Agent 已获得工具授权。</div>
        </section>

        <section className="panel-card">
          <div className="panel-heading">
            <div><h2>工具注册表</h2><p>{tools.length} 个工具定义 · 工具启用与 Agent 授权是两道独立开关</p></div>
          </div>
          <div className="tool-grid">
            {tools.map((tool) => {
              const grant = grantMap.get(tool.code);
              const granted = Boolean(grant?.enabled);
              return (
                <article
                  className={selectedToolCode === tool.code ? "tool-card tool-card-summary selected" : "tool-card tool-card-summary"}
                  key={tool.code}
                >
                  <div className="tool-card-top">
                    <div><strong>{tool.name}</strong><small>{tool.code} · v{tool.version}</small></div>
                    <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                      <StatusBadge status={tool.enabled ? "active" : "disabled"} label={tool.enabled ? "已启用" : "已停用"} />
                      <StatusBadge status={granted ? "verified" : "neutral"} label={granted ? "当前 Agent 已授权" : "未授权"} />
                    </div>
                  </div>
                  <p>{tool.description}</p>
                  <div className="tool-tags">
                    <span>{tool.risk_level} risk</span>
                    <span>{tool.requires_approval ? "需人工审批" : "免审批"}</span>
                    <span>{tool.execution_mode}</span>
                    <span>{tool.side_effect_mode}</span>
                  </div>
                  <div className="tool-card-actions">
                    <button type="button" className="secondary-button compact" onClick={() => setSelectedToolCode(tool.code)}>
                      检视 Schema 与配置 →
                    </button>
                    <button type="button" className="secondary-button compact" disabled={busy || !tool.enabled || !agentId} onClick={() => requestToggleGrant(tool)}>
                      {granted ? "撤销授权" : "授权"}
                    </button>
                  </div>
                </article>
              );
            })}
          </div>
        </section>

        <section className="panel-card">
          <div className="panel-heading">
            <div><h2>工具调用记录</h2><p>{selectedRun ? selectedRun.id : "尚未选择执行 Run"} · 保留输入摘要、结果摘要和审计状态</p></div>
          </div>
          {!runId ? (
            <div className="empty-state">在上方选择一个执行 Run 以查看工具调用与待审批记录。</div>
          ) : calls.length === 0 ? (
            <div className="empty-state">当前 Run 尚无工具调用。</div>
          ) : (
            calls.map((call) => (
              <article className="tool-call-card" key={call.id}>
                <div className="tool-card-top">
                  <div><strong>{call.tool_code}</strong><small>{call.id.slice(0, 8)} · {new Date(call.created_at).toLocaleString()}</small></div>
                  <StatusBadge status={call.status} label={statusLabel[call.status] || call.status} />
                </div>
                <pre>{JSON.stringify(call.input_json, null, 2)}</pre>
                {call.result_json && <pre>{JSON.stringify(call.result_json, null, 2)}</pre>}
                {call.error_message && <p className="tool-error">{call.error_message}</p>}
                {call.status === "awaiting_approval" && (
                  <div className="tool-card-actions">
                    <button type="button" className="primary-button compact" disabled={busy} onClick={() => requestCallApproval(call, true)}>批准调用</button>
                    <button type="button" className="subtle-danger" disabled={busy} onClick={() => requestCallApproval(call, false)}>拒绝调用</button>
                  </div>
                )}
              </article>
            ))
          )}
        </section>

        <footer className="footer-note">OrgOS · 工具权限与调用均经过服务端策略与不可变契约快照校验</footer>
      </main>

      <SideDrawer
        open={Boolean(selectedTool)}
        onClose={() => setSelectedToolCode("")}
        size="md"
        eyebrow="TOOL DEFINITION & GOVERNANCE"
        title={selectedTool?.name || "工具详情"}
        subtitle={selectedTool ? `${selectedTool.code} · v${selectedTool.version} · ${selectedTool.description}` : undefined}
        badge={
          selectedTool ? (
            <StatusBadge status={selectedTool.enabled ? "active" : "disabled"} label={selectedTool.enabled ? "已启用" : "已停用"} />
          ) : undefined
        }
        busy={busy}
      >
        {selectedTool && (
          <>
            <section className="drawer-section">
              <h3>运行属性与操作</h3>
              <div className="tool-tags">
                <span>{selectedTool.risk_level} risk</span>
                <span>{selectedTool.requires_approval ? "需人工审批" : "免审批"}</span>
                <span>{selectedTool.execution_mode}</span>
                <span>{selectedTool.side_effect_mode}</span>
              </div>
              <div className="tool-card-actions">
                <button type="button" className="secondary-button compact" disabled={busy} onClick={() => requestToggleTool(selectedTool)}>
                  {selectedTool.enabled ? "停用工具" : "启用工具"}
                </button>
                <button type="button" className="secondary-button compact" disabled={busy || !selectedTool.enabled || !agentId} onClick={() => requestToggleGrant(selectedTool)}>
                  {grantMap.get(selectedTool.code)?.enabled ? `撤销 ${selectedAgent?.display_name || "Agent"} 授权` : `授权给 ${selectedAgent?.display_name || "当前 Agent"}`}
                </button>
                <button
                  type="button"
                  className="primary-button compact"
                  disabled={busy || !selectedTool.enabled || !grantMap.get(selectedTool.code)?.enabled || selectedRun?.status !== "running"}
                  onClick={() => requestDebugCall(selectedTool)}
                >
                  调试调用
                </button>
              </div>
              {selectedRun?.status !== "running" && (
                <small className="muted">调试调用需要在主页面选择处于 running 状态的 Run，且该工具对当前 Agent 已授权。</small>
              )}
            </section>

            <section className="drawer-section">
              <h3>输入契约（input_schema）</h3>
              <pre>{JSON.stringify(selectedTool.input_schema, null, 2)}</pre>
            </section>

            <section className="drawer-section">
              <h3>当前 Run 的该工具调用（{selectedToolCalls.length}）</h3>
              {!runId ? (
                <small className="muted">尚未选择 Run。</small>
              ) : selectedToolCalls.length === 0 ? (
                <small className="muted">当前 Run 尚无此工具的调用记录。</small>
              ) : (
                selectedToolCalls.map((call) => (
                  <article className="tool-call-card" key={call.id}>
                    <div className="tool-card-top">
                      <div><strong>{call.id.slice(0, 8)}</strong><small>{new Date(call.created_at).toLocaleString()}</small></div>
                      <StatusBadge status={call.status} label={statusLabel[call.status] || call.status} />
                    </div>
                    <pre>{JSON.stringify(call.input_json, null, 2)}</pre>
                    {call.result_json && <pre>{JSON.stringify(call.result_json, null, 2)}</pre>}
                    {call.error_message && <p className="tool-error">{call.error_message}</p>}
                    {call.status === "awaiting_approval" && (
                      <div className="tool-card-actions">
                        <button type="button" className="primary-button compact" disabled={busy} onClick={() => requestCallApproval(call, true)}>批准调用</button>
                        <button type="button" className="subtle-danger" disabled={busy} onClick={() => requestCallApproval(call, false)}>拒绝调用</button>
                      </div>
                    )}
                  </article>
                ))
              )}
            </section>
          </>
        )}
      </SideDrawer>

      {dialog}
    </WorkbenchShell>
  );
}
