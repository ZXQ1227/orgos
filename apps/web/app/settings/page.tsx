"use client";

import Link from "next/link";
import { FormEvent, useCallback, useEffect, useRef, useState } from "react";
import { Icon } from "../../components/icon";
import { OrganizationSwitcher } from "../../components/organization-switcher";
import { Field, Notices, PageHeader, SegmentedTabs } from "../../components/page-parts";
import { StatusBadge } from "../../components/status-badge";
import { WorkbenchShell } from "../../components/workbench-shell";
import { apiJson, errorMessage, postJson } from "../../lib/api";
import { patchQuery, readQueryParam, useOrganizations } from "../../lib/use-organizations";

type RuntimePolicy = {
  organization_id: string;
  max_active_runs: number;
  paused: boolean;
  pause_reason: string | null;
};
type ToolDef = {
  code: string;
  name: string;
  description: string;
  version: string;
  risk_level: string;
  requires_approval: boolean;
  enabled: boolean;
};
type Agent = { id: string; display_name: string; status: string };
type Grant = { id: string; tool_code: string; enabled: boolean; reason: string };
type SettingsTab = "runtime" | "tools" | "recovery";

export default function SystemGovernancePage() {
  const { organizations, orgId, setOrgId, loading: orgsLoading, error: orgsError } = useOrganizations();
  const loadSeq = useRef(0);

  const [tab, setTab] = useState<SettingsTab>("runtime");
  const [policy, setPolicy] = useState<RuntimePolicy | null>(null);
  const [maxActive, setMaxActive] = useState("5");
  const [paused, setPaused] = useState(false);
  const [pauseReason, setPauseReason] = useState("");

  const [tools, setTools] = useState<ToolDef[]>([]);
  const [agents, setAgents] = useState<Agent[]>([]);
  const [selectedAgentId, setSelectedAgentId] = useState("");
  const [grants, setGrants] = useState<Grant[]>([]);

  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => {
    const requested = readQueryParam("tab");
    if (requested === "tools" || requested === "recovery" || requested === "runtime") {
      setTab(requested);
    }
  }, []);

  const switchTab = (next: SettingsTab) => {
    setTab(next);
    patchQuery({ tab: next === "runtime" ? null : next });
  };

  const refresh = useCallback(async (id: string) => {
    if (!id) return;
    const seq = ++loadSeq.current;
    const [p, t, a] = await Promise.all([
      apiJson<RuntimePolicy>(`/organizations/${id}/runtime-policy`),
      apiJson<ToolDef[]>(`/organizations/${id}/tool-registry`),
      apiJson<Agent[]>(`/organizations/${id}/agents`),
    ]);
    if (seq !== loadSeq.current) return;
    setPolicy(p);
    setMaxActive(String(p.max_active_runs));
    setPaused(p.paused);
    setPauseReason(p.pause_reason || "");
    setTools(t);
    setAgents(a);
    setSelectedAgentId((prev) => (prev && a.some((x) => x.id === prev) ? prev : a[0]?.id || ""));
  }, []);

  useEffect(() => {
    setPolicy(null);
    setTools([]);
    setAgents([]);
    setGrants([]);
    setError("");
    setNotice("");
    if (!orgId) return;
    refresh(orgId).catch((cause) => setError(errorMessage(cause, "系统治理数据加载失败")));
  }, [orgId, refresh]);

  useEffect(() => {
    if (!orgId || !selectedAgentId) {
      setGrants([]);
      return;
    }
    let active = true;
    apiJson<Grant[]>(`/organizations/${orgId}/agents/${selectedAgentId}/tool-grants`)
      .then((rows) => {
        if (active) setGrants(rows);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [orgId, selectedAgentId]);

  async function savePolicy(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const updated = await postJson<RuntimePolicy>(
        `/organizations/${orgId}/runtime-policy`,
        {
          max_active_runs: Number(maxActive) || 5,
          paused,
          pause_reason: pauseReason.trim() || null,
        },
        "PUT",
      );
      setPolicy(updated);
      setNotice(updated.paused ? "已暂停该组织的自动执行" : "运行策略已更新");
    } catch (cause) {
      setError(errorMessage(cause, "保存运行策略失败"));
    } finally {
      setBusy(false);
    }
  }

  async function toggleToolEnabled(tool: ToolDef) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await postJson(
        `/organizations/${orgId}/tool-registry/${tool.code}/enabled`,
        { enabled: !tool.enabled, reason: "系统治理面板调整工具状态" },
        "PUT",
      );
      await refresh(orgId);
      setNotice(tool.enabled ? `已停用工具 ${tool.name}` : `已启用工具 ${tool.name}`);
    } catch (cause) {
      setError(errorMessage(cause, "更新工具状态失败"));
    } finally {
      setBusy(false);
    }
  }

  async function toggleGrant(tool: ToolDef) {
    if (!selectedAgentId) return;
    const current = grants.find((g) => g.tool_code === tool.code)?.enabled || false;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await postJson(`/organizations/${orgId}/agents/${selectedAgentId}/tool-grants`, {
        tool_code: tool.code,
        enabled: !current,
        reason: "系统治理面板调整 Agent 工具授权",
      });
      const updated = await apiJson<Grant[]>(
        `/organizations/${orgId}/agents/${selectedAgentId}/tool-grants`,
      );
      setGrants(updated);
      setNotice(!current ? `已授权 ${tool.name}` : `已撤销 ${tool.name} 授权`);
    } catch (cause) {
      setError(errorMessage(cause, "更新工具授权失败"));
    } finally {
      setBusy(false);
    }
  }

  if (orgsLoading) return <main className="loading">正在加载系统与治理…</main>;
  if (!organizations.length) {
    return (
      <main className="onboarding">
        <img src="/orgos-logo.png" alt="OrgOS" className="onboarding-logo" />
        <h1>请先创建公司</h1>
        <Link href="/">返回指挥台</Link>
      </main>
    );
  }

  return (
    <WorkbenchShell
      activePath="/settings"
      title="系统与治理"
      workspaceSwitcher={
        <OrganizationSwitcher organizations={organizations} value={orgId} onChange={setOrgId} ariaLabel="切换公司" />
      }
      headerActions={
        <button
          type="button"
          className="icon-button"
          title="刷新"
          aria-label="刷新"
          onClick={() => void refresh(orgId)}
        >
          <Icon name="refresh" size={15} />
        </button>
      }
    >
      <main className="content">
        <PageHeader
          eyebrow="SYSTEM & RUNTIME GOVERNANCE"
          title="系统与治理"
          detail="低频安全开关与专业审计控制面：管理并发上限、全局紧急暂停、工具显式授权以及高危异常核实恢复。"
        />

        <SegmentedTabs
          label="系统治理分区"
          value={tab}
          onChange={switchTab}
          tabs={[
            { id: "runtime", label: "运行控制" },
            { id: "tools", label: "工具与授权", count: tools.length },
            { id: "recovery", label: "底层执行与异常恢复" },
          ]}
        />

        <Notices
          error={error || orgsError}
          notice={notice}
          onClearError={() => setError("")}
          onClearNotice={() => setNotice("")}
        />

        {tab === "runtime" && (
          <section className="panel-card">
            <div className="panel-heading">
              <div>
                <h2>组织运行策略</h2>
                <p>控制并发执行容量与全局紧急熔断开关</p>
              </div>
              {policy && (
                <StatusBadge
                  status={policy.paused ? "needs_attention" : "done"}
                  label={policy.paused ? "已暂停" : "自动推进中"}
                />
              )}
            </div>
            <form onSubmit={savePolicy} className="stack-form" style={{ maxWidth: 480 }}>
              <Field label="最大并发运行数">
                <input
                  type="number"
                  min={1}
                  max={100}
                  value={maxActive}
                  onChange={(e) => setMaxActive(e.target.value)}
                />
              </Field>
              <label style={{ display: "flex", alignItems: "center", gap: 8, cursor: "pointer", fontSize: 14 }}>
                <input
                  type="checkbox"
                  checked={paused}
                  onChange={(e) => setPaused(e.target.checked)}
                />
                <span>暂停该组织所有新任务执行（紧急熔断）</span>
              </label>
              {paused && (
                <Field label="暂停说明">
                  <input
                    value={pauseReason}
                    onChange={(e) => setPauseReason(e.target.value)}
                    placeholder="例如：核查外部策略期间临时暂停"
                  />
                </Field>
              )}
              <button type="submit" className="primary-button" disabled={busy}>
                {busy ? "保存中…" : "保存运行策略"}
              </button>
            </form>
          </section>
        )}

        {tab === "tools" && (
          <section className="panel-card">
            <div className="panel-heading">
              <div>
                <h2>工具注册表与显式授权</h2>
                <p>默认最小权限原则：所有工具须同时启用且显式授予给指定 Agent 才可调用</p>
              </div>
              {agents.length > 0 && (
                <select
                  aria-label="选择授权目标 Agent"
                  value={selectedAgentId}
                  onChange={(e) => setSelectedAgentId(e.target.value)}
                >
                  {agents.map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.display_name}
                    </option>
                  ))}
                </select>
              )}
            </div>
            <div className="tool-grid">
              {tools.map((tool) => {
                const granted = Boolean(grants.find((g) => g.tool_code === tool.code)?.enabled);
                return (
                  <article className="tool-card tool-card-summary" key={tool.code}>
                    <div className="tool-card-top">
                      <div>
                        <strong>{tool.name}</strong>
                        <small>{tool.code} · v{tool.version}</small>
                      </div>
                      <StatusBadge
                        status={tool.enabled ? "active" : "disabled"}
                        label={tool.enabled ? "已启用" : "已停用"}
                      />
                    </div>
                    <p>{tool.description}</p>
                    <div className="tool-card-actions">
                      <button
                        type="button"
                        className="secondary-button compact"
                        disabled={busy}
                        onClick={() => void toggleToolEnabled(tool)}
                      >
                        {tool.enabled ? "停用工具" : "启用工具"}
                      </button>
                      <button
                        type="button"
                        className={granted ? "secondary-button compact" : "primary-button compact"}
                        disabled={busy || !tool.enabled || !selectedAgentId}
                        onClick={() => void toggleGrant(tool)}
                      >
                        {granted ? "撤销当前 Agent 授权" : "授权给当前 Agent"}
                      </button>
                    </div>
                  </article>
                );
              })}
            </div>
          </section>
        )}

        {tab === "recovery" && (
          <section className="panel-card">
            <div className="panel-heading">
              <div>
                <h2>专业审计与异常恢复台</h2>
                <p>用于排查底层 Run 事件流、工具调用审计与 unknown_outcome 证据核实恢复</p>
              </div>
            </div>
            <div className="inline-action-bar">
              <Link className="primary-button compact" href={`/execution?orgId=${encodeURIComponent(orgId)}&tab=recovery`}>
                打开异常恢复核实台 →
              </Link>
              <Link className="secondary-button compact" href={`/execution?orgId=${encodeURIComponent(orgId)}`}>
                查看完整运行事件日志 →
              </Link>
              <Link className="secondary-button compact" href={`/tasks?orgId=${encodeURIComponent(orgId)}`}>
                打开完整任务与时间线视图 →
              </Link>
            </div>
          </section>
        )}
      </main>
    </WorkbenchShell>
  );
}
