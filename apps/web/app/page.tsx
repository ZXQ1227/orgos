"use client";

import { apiFetch, formatApiError } from "../lib/api";
import { AgentWorkStatus } from "../components/agent-work-status";
import { AgentIdentityCard } from "../components/agent-identity-card";
import { Icon } from "../components/icon";
import { OrganizationSwitcher } from "../components/organization-switcher";
import { WorkbenchSidebar } from "../components/workbench-shell";

import { FormEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";

type Organization = { id: string; name: string; slug: string; description?: string | null; status: string };
type Department = { id: string; name: string; slug: string; parent_id?: string | null };
type Role = { id: string; name: string; code: string; department_id?: string | null; responsibility: string; risk_ceiling: string };
type Agent = { id: string; display_name: string; role_id: string; provider?: string | null; model?: string | null; status: string };
type AgentCapability = { id: string; organization_id: string; agent_id: string; code: string; proficiency: number; verified: boolean; status: string; evidence?: string | null };
type Goal = { id: string; title: string; description: string; status: string; success_metrics: Array<{name?: string; target?: string | number}>; due_at?: string | null };
type Task = { id: string; title: string; description?: string | null; status: string; goal_id?: string | null; owner_role_id?: string | null; owner_agent_id?: string | null; acceptance_criteria: string[]; budget_limit?: number | null };
type Tab = "overview" | "organization" | "goals" | "tasks" | "agents";
type Snapshot = { departments: Department[]; roles: Role[]; agents: Agent[]; capabilities: Record<string, AgentCapability[]>; capabilityErrors: Record<string, boolean>; capabilityLoadingByAgent: Record<string, boolean>; capabilityLoading: boolean; goals: Goal[]; tasks: Task[] };

const emptySnapshot: Snapshot = { departments: [], roles: [], agents: [], capabilities: {}, capabilityErrors: {}, capabilityLoadingByAgent: {}, capabilityLoading: false, goals: [], tasks: [] };
const statusLabel: Record<string, string> = { backlog: "待规划", ready: "待执行", running: "执行中", blocked: "受阻", review: "待验收", done: "已完成", failed: "失败", cancelled: "已取消" };

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await apiFetch(`/api/orgos/api/v1${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers || {}) },
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(formatApiError(payload.detail, response.status));
  return payload as T;
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return <label className="field"><span>{label}</span>{children}</label>;
}

function SectionTitle({ eyebrow, title, detail, action }: { eyebrow: string; title: string; detail: string; action?: React.ReactNode }) {
  return <div className="section-title"><div><div className="eyebrow">{eyebrow}</div><h1>{title}</h1><p>{detail}</p></div>{action}</div>;
}

export default function Home() {
  const snapshotRequestSequence = useRef(0);
  const [organizations, setOrganizations] = useState<Organization[]>([]);
  const [organizationId, setOrganizationId] = useState("");
  const [snapshot, setSnapshot] = useState<Snapshot>(emptySnapshot);
  const [tab, setTab] = useState<Tab>("overview");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [orgName, setOrgName] = useState("");
  const [orgSlug, setOrgSlug] = useState("");
  const [orgDescription, setOrgDescription] = useState("");

  const refreshOrganizations = useCallback(async (preferredId?: string) => {
    const rows = await request<Organization[]>("/organizations");
    setOrganizations(rows);
    const nextId = preferredId || organizationId || rows[0]?.id || "";
    setOrganizationId(rows.some((item) => item.id === nextId) ? nextId : (rows[0]?.id || ""));
    return rows;
  }, [organizationId]);

  const refreshSnapshot = useCallback(async (id: string) => {
    const requestSequence = ++snapshotRequestSequence.current;
    if (!id) { setSnapshot(emptySnapshot); return; }
    const root = `/organizations/${id}`;
    const [departments, roles, agents, goals, tasks] = await Promise.all([
      request<Department[]>(`${root}/departments`),
      request<Role[]>(`${root}/roles`),
      request<Agent[]>(`${root}/agents`),
      request<Goal[]>(`${root}/goals`),
      request<Task[]>(`${root}/tasks`),
    ]);
    // Publish the core organization snapshot immediately; capability inventory loads progressively below.
    if (requestSequence === snapshotRequestSequence.current) {
      setSnapshot({ departments, roles, agents, capabilities: {}, capabilityErrors: {}, capabilityLoadingByAgent: Object.fromEntries(agents.map((agent) => [agent.id, true])), capabilityLoading: agents.length > 0, goals, tasks });
    }
    // Keep the existing per-Agent API contract, but cap concurrent requests to avoid a burst for large directories.
    for (let index = 0; index < agents.length; index += 6) {
      if (requestSequence !== snapshotRequestSequence.current) return;
      const batch = agents.slice(index, index + 6);
      const entries = await Promise.all(batch.map(async (agent) => {
        try {
          const records = await request<AgentCapability[]>(`${root}/agents/${agent.id}/capabilities`);
          return [agent.id, records, false] as const;
        } catch {
          // Capability data is supplemental; one failed Agent endpoint must not block the core snapshot.
          return [agent.id, [] as AgentCapability[], true] as const;
        }
      }));
      if (requestSequence !== snapshotRequestSequence.current) return;
      const batchCapabilities = Object.fromEntries(entries.map(([agentId, records]) => [agentId, records]));
      const batchErrors = Object.fromEntries(entries.filter(([, , failed]) => failed).map(([agentId]) => [agentId, true]));
      setSnapshot((current) => ({
        ...current,
        capabilities: { ...current.capabilities, ...batchCapabilities },
        capabilityErrors: { ...current.capabilityErrors, ...batchErrors },
        capabilityLoadingByAgent: { ...current.capabilityLoadingByAgent, ...Object.fromEntries(entries.map(([agentId]) => [agentId, false])) },
      }));
    }
    // Organization switches and overlapping refreshes must never let an older response overwrite newer data.
    if (requestSequence === snapshotRequestSequence.current) {
      setSnapshot((current) => ({ ...current, capabilityLoading: false }));
    }
  }, []);

  useEffect(() => {
    const requestedTab = new URLSearchParams(window.location.search).get("tab");
    if (["overview", "organization", "goals", "tasks", "agents"].includes(requestedTab || "")) setTab(requestedTab as Tab);
  }, []);

  useEffect(() => {
    let active = true;
    const loadOrganizations = () => {
      request<Organization[]>("/organizations")
        .then((rows) => {
          if (!active) return;
          setError("");
          setOrganizations(rows);
          setOrganizationId((current) =>
            rows.some((item) => item.id === current) ? current : (rows[0]?.id || ""),
          );
        })
        .catch((err: Error) => { if (active) setError(err.message); })
        .finally(() => { if (active) setLoading(false); });
    };
    loadOrganizations();
    window.addEventListener("orgos-auth-token-change", loadOrganizations);
    return () => {
      active = false;
      window.removeEventListener("orgos-auth-token-change", loadOrganizations);
    };
  }, []);

  useEffect(() => {
    if (!organizationId) { setSnapshot(emptySnapshot); return; }
    let active = true;
    setSnapshot(emptySnapshot);
    refreshSnapshot(organizationId).catch((err: Error) => { if (active) setError(err.message); });
    return () => { active = false; };
  }, [organizationId, refreshSnapshot]);

  const selectedOrg = organizations.find((item) => item.id === organizationId);
  const completedTasks = snapshot.tasks.filter((item) => item.status === "done").length;
  const activeTasks = snapshot.tasks.filter((item) => ["ready", "running", "review"].includes(item.status)).length;
  const progress = snapshot.tasks.length ? Math.round((completedTasks / snapshot.tasks.length) * 100) : 0;
  const roleById = useMemo(() => new Map(snapshot.roles.map((item) => [item.id, item.name])), [snapshot.roles]);
  const agentById = useMemo(() => new Map(snapshot.agents.map((item) => [item.id, item.display_name])), [snapshot.agents]);
  // Registry inventory only: role requirements are not structured in the current domain model.
  const capabilityOverview = useMemo(() => {
    const activeVerified = snapshot.agents.flatMap((agent) =>
      (snapshot.capabilities[agent.id] || [])
        .filter((capability) => capability.status === "active" && capability.verified)
        .map((capability) => ({ agent, capability }))
    );
    const pending = snapshot.agents.reduce((total, agent) =>
      total + (snapshot.capabilities[agent.id] || []).filter((capability) => capability.status === "active" && !capability.verified).length, 0);
    const inactive = snapshot.agents.reduce((total, agent) =>
      total + (snapshot.capabilities[agent.id] || []).filter((capability) => capability.status !== "active").length, 0);
    const agentsWithVerified = new Set(activeVerified.map(({ agent }) => agent.id)).size;
    const byCode = new Map<string, Set<string>>();
    for (const { agent, capability } of activeVerified) {
      const owners = byCode.get(capability.code) || new Set<string>();
      owners.add(agent.id);
      byCode.set(capability.code, owners);
    }
    const capabilityRows = [...byCode.entries()]
      .map(([code, owners]) => ({ code, agentCount: owners.size }))
      .sort((a, b) => b.agentCount - a.agentCount || a.code.localeCompare(b.code))
      .slice(0, 8);
    // Include every department, including zero-coverage departments, so the inventory does not hide gaps.
    const byDepartment = new Map<string, { name: string; agentIds: Set<string>; codes: Set<string> }>(
      snapshot.departments.map((department) => [department.id, {
        name: department.name, agentIds: new Set<string>(), codes: new Set<string>(),
      }])
    );
    for (const { agent, capability } of activeVerified) {
      const role = snapshot.roles.find((item) => item.id === agent.role_id);
      const department = snapshot.departments.find((item) => item.id === role?.department_id);
      const key = department?.id || "__unassigned__";
      const entry = byDepartment.get(key) || { name: department?.name || "未归属部门", agentIds: new Set<string>(), codes: new Set<string>() };
      entry.agentIds.add(agent.id);
      entry.codes.add(capability.code);
      byDepartment.set(key, entry);
    }
    const departmentRows = [...byDepartment.entries()]
      .map(([id, entry]) => ({ id, name: entry.name, agentCount: entry.agentIds.size, capabilityCount: entry.codes.size }))
      .sort((a, b) => b.capabilityCount - a.capabilityCount || a.name.localeCompare(b.name));
    return { verifiedCount: activeVerified.length, agentsWithVerified, pending, inactive, capabilityRows, departmentRows };
  }, [snapshot]);


  async function runAction(action: () => Promise<void>, success: string) {
    setBusy(true); setError(""); setNotice("");
    try { await action(); setNotice(success); }
    catch (err) { setError(err instanceof Error ? err.message : "操作失败"); }
    finally { setBusy(false); }
  }

  async function createOrganization(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    await runAction(async () => {
      const item = await request<Organization>("/organizations", { method: "POST", body: JSON.stringify({ name: orgName, slug: orgSlug, description: orgDescription || null }) });
      await refreshOrganizations(item.id);
      setOrgName(""); setOrgSlug(""); setOrgDescription("");
    }, "公司已创建");
  }

  async function createDepartment(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); const form = new FormData(event.currentTarget);
    await runAction(async () => {
      await request(`/organizations/${organizationId}/departments`, { method: "POST", body: JSON.stringify({ name: form.get("name"), slug: form.get("slug"), parent_id: form.get("parent_id") || null }) });
      await refreshSnapshot(organizationId); (event.target as HTMLFormElement).reset();
    }, "部门已创建");
  }

  async function createRole(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); const form = new FormData(event.currentTarget);
    await runAction(async () => {
      await request(`/organizations/${organizationId}/roles`, { method: "POST", body: JSON.stringify({ name: form.get("name"), code: form.get("code"), department_id: form.get("department_id") || null, responsibility: form.get("responsibility"), risk_ceiling: form.get("risk_ceiling"), authority_scope: [] }) });
      await refreshSnapshot(organizationId); (event.target as HTMLFormElement).reset();
    }, "岗位已创建");
  }

  async function createAgent(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); const form = new FormData(event.currentTarget);
    await runAction(async () => {
      await request(`/organizations/${organizationId}/agents`, { method: "POST", body: JSON.stringify({ display_name: form.get("display_name"), role_id: form.get("role_id"), provider: form.get("provider") || null, model: form.get("model") || null }) });
      await refreshSnapshot(organizationId); (event.target as HTMLFormElement).reset();
    }, "Agent 实例已登记");
  }

  async function createGoal(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); const form = new FormData(event.currentTarget);
    await runAction(async () => {
      await request(`/organizations/${organizationId}/goals`, { method: "POST", body: JSON.stringify({ title: form.get("title"), description: form.get("description"), success_metrics: String(form.get("success_metrics") || "").split("\n").filter(Boolean).map((line) => ({ name: line.trim() })), due_at: form.get("due_at") ? new Date(String(form.get("due_at"))).toISOString() : null }) });
      await refreshSnapshot(organizationId); (event.target as HTMLFormElement).reset();
    }, "经营目标已创建");
  }

  async function createTask(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); const form = new FormData(event.currentTarget);
    await runAction(async () => {
      await request(`/organizations/${organizationId}/tasks`, { method: "POST", body: JSON.stringify({ title: form.get("title"), description: form.get("description") || null, goal_id: form.get("goal_id") || null, owner_role_id: form.get("owner_role_id") || null, owner_agent_id: form.get("owner_agent_id") || null, acceptance_criteria: String(form.get("acceptance_criteria")).split("\n").map((line) => line.trim()).filter(Boolean), budget_limit: form.get("budget_limit") ? Number(form.get("budget_limit")) : null }) });
      await refreshSnapshot(organizationId); (event.target as HTMLFormElement).reset();
    }, "任务已创建");
  }

  async function transitionTask(task: Task, target: string) {
    await runAction(async () => {
      await request(`/organizations/${organizationId}/tasks/${task.id}/transitions`, { method: "POST", body: JSON.stringify({ target_status: target }) });
      await refreshSnapshot(organizationId);
    }, `任务状态已更新：${statusLabel[target] || target}`);
  }


  if (loading) return (
    <main className="loading">
      <div className="loading-inner">
        <img src="/orgos-logo.png" alt="OrgOS" className="onboarding-logo" />
        <span>正在连接 OrgOS…</span>
      </div>
    </main>
  );

  if (!organizations.length) return (
    <main className="onboarding">
      <div className="onboarding-card">
        <div className="onboarding-brand">
          <img src="/orgos-logo.png" alt="OrgOS" className="onboarding-logo" />
        </div>
        <div className="eyebrow">YOUR AI COMPANY STARTS HERE</div>
        <h1>先建立你的第一家公司。</h1>
        <p>创建组织后，你可以定义部门、岗位、经营目标和任务，并通过执行控制台观察和治理 Agent 运行。</p>
        <form onSubmit={createOrganization} className="stack-form">
          <Field label="公司名称"><input required value={orgName} onChange={(e) => setOrgName(e.target.value)} placeholder="例如：OrgOS Studio" /></Field>
          <Field label="唯一标识（英文小写）"><input required pattern="[a-z0-9]+(?:-[a-z0-9]+)*" value={orgSlug} onChange={(e) => setOrgSlug(e.target.value)} placeholder="orgos-studio" /></Field>
          <Field label="公司简介"><textarea value={orgDescription} onChange={(e) => setOrgDescription(e.target.value)} placeholder="这家公司要实现什么目标？" rows={3} /></Field>
          <button className="primary-button" disabled={busy}>{busy ? "创建中…" : "创建公司 →"}</button>
        </form>
        {error && <div className="alert error" role="alert"><span>{error}</span><button type="button" aria-label="关闭提示" onClick={() => setError("")}>×</button></div>}
      </div>
    </main>
  );

  return (
    <main className="shell">
      <WorkbenchSidebar
        activePath="/"
        activeHomeTab={tab}
        onHomeTabChange={setTab}
        workspaceSwitcher={
          <OrganizationSwitcher
            organizations={organizations}
            value={organizationId}
            onChange={setOrganizationId}
            ariaLabel="切换公司"
          />
        }
      />

      <section className="main-panel">
        <header className="topbar"><div><span className="breadcrumb">ORGOS / WORKSPACE /</span> {selectedOrg?.name || "公司"}</div><div className="topbar-right"><span className="connection"><i />API 已连接</span><button type="button" className="icon-button" title="刷新数据" aria-label="刷新数据" onClick={() => refreshSnapshot(organizationId)}><Icon name="refresh" size={15} /></button></div></header>
        <div className="content">
          {error && <div className="alert error">{error}<button onClick={() => setError("")}>×</button></div>}
          {notice && <div className="alert success">{notice}<button onClick={() => setNotice("")}>×</button></div>}

          {tab === "overview" && <>
            <SectionTitle eyebrow="COMPANY COMMAND CENTER" title="公司指挥中心" detail="从经营目标到 Agent 执行，集中掌握公司的工作进展与待处理事项。" action={<button className="primary-button compact" onClick={() => setTab("goals")}>＋ 新建目标</button>} />
            <section className="panel-card" style={{ marginBottom: 16 }}>
              <div className="panel-heading">
                <div><h2>快速开始</h2><p>完成以下几步，让你的 AI 公司从组织架构走向实际工作。</p></div>
                <span className="pill neutral">{[snapshot.roles.length > 0, snapshot.agents.length > 0, snapshot.goals.length > 0, snapshot.tasks.length > 0].filter(Boolean).length}/4 已完成</span>
              </div>
              <div className="quick-start-grid">
                {[
                  { done: snapshot.roles.length > 0, title: "定义组织与岗位", detail: "建立部门和职责边界", target: "organization" as Tab, action: "设置组织" },
                  { done: snapshot.agents.length > 0, title: "登记 Agent", detail: "将 Agent 绑定到岗位", target: "agents" as Tab, action: "登记 Agent" },
                  { done: snapshot.goals.length > 0, title: "创建经营目标", detail: "明确希望交付的业务结果", target: "goals" as Tab, action: "创建目标" },
                  { done: snapshot.tasks.length > 0, title: "创建第一项任务", detail: "设定负责人和验收标准", target: "tasks" as Tab, action: "创建任务" },
                ].map((step, index) => (
                  <div className="quick-start-step" key={step.target}>
                    <div className="quick-start-step-top"><span className={step.done ? "quick-start-number done" : "quick-start-number"}>{step.done ? "✓" : index + 1}</span><span className={step.done ? "pill completed" : "pill neutral"}>{step.done ? "已完成" : "待完成"}</span></div>
                    <strong>{step.title}</strong><small>{step.detail}</small>
                    <button className="text-button" onClick={() => setTab(step.target)}>{step.action} →</button>
                  </div>
                ))}
              </div>
            </section>
            <div className="metric-grid">
              <div className="metric-card"><span>经营目标</span><strong>{snapshot.goals.length}</strong><small>已登记目标</small></div>
              <div className="metric-card"><span>任务总数</span><strong>{snapshot.tasks.length}</strong><small>{activeTasks} 项正在推进</small></div>
              <div className="metric-card"><span>已完成任务</span><strong>{completedTasks}</strong><small>任务完成率 {progress}%</small></div>
              <div className="metric-card"><span>组织规模</span><strong>{snapshot.departments.length + snapshot.roles.length}</strong><small>{snapshot.departments.length} 个部门 · {snapshot.roles.length} 个岗位</small></div>
            </div>
            <section className="panel-card agent-work-panel">
              <div className="panel-heading">
                <div><h2>Agent 工作状态</h2><p>查看已登记 Agent 的当前状态与岗位归属</p></div>
                <button className="text-button" onClick={() => setTab("agents")}>管理 Agent →</button>
              </div>
              {snapshot.agents.length ? <div className="agent-work-grid">{snapshot.agents.slice(0, 6).map((agent) => (
                <article className="agent-work-card" key={agent.id}>
                  <span className="agent-work-avatar">✳</span>
                  <div className="agent-work-copy"><strong>{agent.display_name}</strong><small>{roleById.get(agent.role_id) || "未绑定岗位"}{agent.model ? ` · ${agent.model}` : ""}</small></div>
                  <AgentWorkStatus status={agent.status} />
                </article>
              ))}</div> : <div className="empty-state">还没有登记 Agent。先定义岗位，再将 Agent 加入组织。</div>}
              <p className="agent-status-note">状态来自 Agent Registry 的 status 字段。实时运行心跳、当前任务与执行健康度将在后续 Runtime 数据接入后展示。</p>
            </section>
            <div className="overview-grid">
              <section className="panel-card"><div className="panel-heading"><div><h2>经营目标</h2><p>当前公司希望实现的结果</p></div><button className="text-button" onClick={() => setTab("goals")}>查看全部 →</button></div>
                {snapshot.goals.length ? snapshot.goals.slice(0, 4).map((goal) => <div className="goal-row" key={goal.id}><div className="goal-icon">◎</div><div className="grow"><strong>{goal.title}</strong><small>{goal.description}</small></div><span className="pill neutral">{goal.status}</span></div>) : <div className="empty-state">还没有经营目标。先定义公司要达成的结果。</div>}
              </section>
              <section className="panel-card"><div className="panel-heading"><div><h2>任务进展</h2><p>从明确负责人开始推进执行</p></div><button className="text-button" onClick={() => setTab("tasks")}>任务中心 →</button></div>
                <div className="progress-wrap"><div className="progress-label"><span>完成进度</span><strong>{progress}%</strong></div><div className="progress-track"><div style={{ width: `${progress}%` }} /></div></div>
                <div className="mini-stats"><div><strong>{activeTasks}</strong><span>推进中</span></div><div><strong>{snapshot.tasks.filter((t) => t.status === "blocked").length}</strong><span>受阻</span></div><div><strong>{completedTasks}</strong><span>已完成</span></div></div>
              </section>
            </div>
            <div className="panel-card"><div className="panel-heading"><div><h2>最近任务</h2><p>需要关注的近期工作</p></div><button className="text-button" onClick={() => setTab("tasks")}>打开任务中心 →</button></div>
              {snapshot.tasks.length ? <div className="table-wrap"><table><thead><tr><th>任务</th><th>负责人</th><th>状态</th><th>验收标准</th></tr></thead><tbody>{snapshot.tasks.slice(0, 5).map((task) => <tr key={task.id}><td><strong>{task.title}</strong></td><td>{task.owner_agent_id ? agentById.get(task.owner_agent_id) || "Agent" : task.owner_role_id ? roleById.get(task.owner_role_id) || "岗位" : "未分配"}</td><td><span className={`pill ${task.status}`}>{statusLabel[task.status] || task.status}</span></td><td>{task.acceptance_criteria.length} 项</td></tr>)}</tbody></table></div> : <div className="empty-state">任务将在这里汇总。创建一个目标，再把它拆成可交付的工作。</div>}
            </div>
          </>}

          {tab === "organization" && <>
            <SectionTitle eyebrow="ORG STRUCTURE" title="组织与岗位" detail="先定义责任边界，再将 Agent 实例配置到岗位上。" />
            <section className="panel-card org-capability-panel">
              <div className="panel-heading">
                <div><h2>组织能力分布</h2><p>基于 Agent Capability Registry 的已验证能力汇总，不代表岗位要求匹配度</p></div>
                <a className="text-button" href="/dispatch">管理能力 →</a>
              </div>
              <div className="org-capability-metrics">
                <div><strong>{capabilityOverview.verifiedCount}</strong><span>有效已验证能力记录</span></div>
                <div><strong>{capabilityOverview.agentsWithVerified}/{snapshot.agents.length}</strong><span>拥有已验证能力的 Agent</span></div>
                <div><strong>{capabilityOverview.pending}</strong><span>待验证记录</span></div>
                <div><strong>{capabilityOverview.inactive}</strong><span>已停用记录</span></div>
              </div>
              {Object.keys(snapshot.capabilityErrors).length > 0 && <p className="org-capability-warning">{Object.keys(snapshot.capabilityErrors).length} 个 Agent 的能力数据加载失败，当前汇总可能不完整，请刷新后重试。</p>}
              <div className="org-capability-columns">
                <div>
                  <h3>能力分布</h3>
                  {capabilityOverview.capabilityRows.length ? capabilityOverview.capabilityRows.map((item) => <div className="org-capability-row" key={item.code}><span>{item.code}</span><div className="org-capability-bar"><i style={{ width: (snapshot.agents.length ? item.agentCount / snapshot.agents.length * 100 : 0) + "%" }} /></div><small>{item.agentCount} 个 Agent</small></div>) : <div className="org-capability-empty">尚无有效且已验证的能力记录</div>}
                </div>
                <div>
                  <h3>部门能力覆盖</h3>
                  {capabilityOverview.departmentRows.length ? capabilityOverview.departmentRows.map((item) => <div className="org-department-capability" key={item.id}><strong>{item.name}</strong><span>{item.agentCount} 个 Agent · {item.capabilityCount} 种已验证能力</span></div>) : <div className="org-capability-empty">完成 Agent 能力登记与验证后，这里会汇总各部门的能力分布</div>}
                </div>
              </div>
              <p className="org-capability-footnote">{snapshot.capabilityLoading ? "正在加载 Agent 能力记录，统计结果会随数据返回逐步更新。" : "统计口径：仅计入 status=active 且 verified=true 的能力；按 Agent 去重统计能力覆盖人数。当前岗位职责为文本字段，尚不能据此计算岗位能力缺口或匹配分。"}</p>
            </section>
            <div className="two-column">
              <section className="panel-card"><div className="panel-heading"><div><h2>部门</h2><p>{snapshot.departments.length} 个部门</p></div></div>
                <div className="department-grid">{snapshot.departments.map((dept) => {
                  const parent = snapshot.departments.find((item) => item.id === dept.parent_id);
                  const departmentRoles = snapshot.roles.filter((role) => role.department_id === dept.id);
                  return <article className="department-card" key={dept.id}>
                    <div className="department-card-icon">▦</div>
                    <div className="department-card-copy"><strong>{dept.name}</strong><small>{parent ? `隶属 ${parent.name}` : "一级部门"} · {dept.slug}</small></div>
                    <span className="department-count">{departmentRoles.length} 个岗位</span>
                  </article>;
                })}</div>
                {!snapshot.departments.length && <div className="empty-state">还没有部门。</div>}
                <details className="inline-form"><summary>＋ 添加部门</summary><form onSubmit={createDepartment} className="stack-form"><Field label="部门名称"><input name="name" required placeholder="产品部" /></Field><Field label="标识"><input name="slug" required pattern="[a-z0-9]+(?:-[a-z0-9]+)*" placeholder="product" /></Field><Field label="上级部门"><select name="parent_id"><option value="">无（一级部门）</option>{snapshot.departments.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}</select></Field><button className="primary-button" disabled={busy}>保存部门</button></form></details>
              </section>
              <section className="panel-card"><div className="panel-heading"><div><h2>岗位</h2><p>{snapshot.roles.length} 个岗位定义</p></div></div>
                <div className="role-directory">{snapshot.roles.map((role) => {
                  const department = snapshot.departments.find((item) => item.id === role.department_id);
                  const assignedAgents = snapshot.agents.filter((agent) => agent.role_id === role.id).length;
                  const responsibilityTags = role.responsibility.split(/[、，,；;。/|]+/).map((item) => item.trim()).filter(Boolean).slice(0, 4);
                  return <article className="role-directory-card" key={role.id}>
                    <div className="role-directory-top"><span className="role-icon">◇</span><span className={`risk-tag risk-${role.risk_ceiling.toLowerCase()}`}>{({low:"低风险",medium:"中风险",high:"高风险",critical:"关键风险"} as Record<string,string>)[role.risk_ceiling.toLowerCase()] || role.risk_ceiling}</span></div>
                    <h3>{role.name}</h3>
                    <div className="role-directory-department">{department?.name || "暂未归属部门"} · {role.code}</div>
                    <p>{role.responsibility}</p>
                    {responsibilityTags.length > 0 && <div className="agent-capability-tags">{responsibilityTags.map((tag) => <span className="agent-capability-tag" key={tag}>{tag}</span>)}</div>}
                    <div className="role-directory-foot"><span>{assignedAgents} 个 Agent 已绑定</span><span>职责与风险边界</span></div>
                  </article>;
                })}</div>
                {!snapshot.roles.length && <div className="empty-state">还没有岗位定义。</div>}
                <details className="inline-form"><summary>＋ 添加岗位</summary><form onSubmit={createRole} className="stack-form"><Field label="岗位名称"><input name="name" required placeholder="产品负责人" /></Field><Field label="岗位编码"><input name="code" required pattern="[a-z0-9_.-]+" placeholder="product_owner" /></Field><Field label="所属部门"><select name="department_id"><option value="">暂不归属</option>{snapshot.departments.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}</select></Field><Field label="核心职责"><textarea name="responsibility" required rows={2} placeholder="对产品目标和交付结果负责" /></Field><Field label="风险上限"><select name="risk_ceiling"><option value="low">低风险</option><option value="medium">中风险</option><option value="high">高风险</option><option value="critical">关键风险</option></select></Field><button className="primary-button" disabled={busy}>保存岗位</button></form></details>
              </section>
            </div>
          </>}

          {tab === "goals" && <>
            <SectionTitle eyebrow="BUSINESS GOALS" title="经营目标" detail="目标描述预期结果，成功指标用于判断是否真正达成。" />
            <div className="panel-card form-card"><h2>创建经营目标</h2><form onSubmit={createGoal} className="goal-form"><Field label="目标名称"><input name="title" required placeholder="例如：完成 OrgOS 首个可用版本" /></Field><Field label="目标描述"><textarea name="description" required rows={3} placeholder="为什么要做？希望带来什么业务结果？" /></Field><Field label="成功指标（每行一项）"><textarea name="success_metrics" rows={3} placeholder={"完成 1 个端到端业务流程\n关键操作有审计记录"} /></Field><Field label="截止日期"><input name="due_at" type="date" /></Field><button className="primary-button" disabled={busy}>＋ 创建目标</button></form></div>
            <div className="goal-list">{snapshot.goals.map((goal) => <article className="panel-card goal-card" key={goal.id}><div className="goal-card-top"><span className="goal-icon">◎</span><span className="pill neutral">{goal.status}</span></div><h2>{goal.title}</h2><p>{goal.description}</p>{goal.success_metrics.length > 0 && <div className="criteria"><strong>成功指标</strong>{goal.success_metrics.map((metric, i) => <span key={i}>✓ {metric.name || metric.target}</span>)}</div>}<small className="muted">{goal.due_at ? `截止 ${new Date(goal.due_at).toLocaleDateString()}` : "未设置截止日期"}</small></article>)}</div>
            {!snapshot.goals.length && <div className="empty-state">还没有经营目标。创建第一个目标，明确这家公司的方向。</div>}
          </>}

          {tab === "tasks" && <>
            <SectionTitle eyebrow="TASK MANAGEMENT" title="任务中心" detail="每项工作都应有负责人、验收标准和明确状态。" />
            <div className="panel-card form-card"><h2>创建任务</h2><form onSubmit={createTask} className="goal-form"><Field label="任务名称"><input name="title" required placeholder="完成产品需求文档" /></Field><Field label="任务描述"><textarea name="description" rows={2} placeholder="具体要完成什么？" /></Field><Field label="关联目标"><select name="goal_id"><option value="">不关联目标</option>{snapshot.goals.map((goal) => <option key={goal.id} value={goal.id}>{goal.title}</option>)}</select></Field><Field label="负责人岗位"><select name="owner_role_id"><option value="">暂不分配</option>{snapshot.roles.map((role) => <option key={role.id} value={role.id}>{role.name}</option>)}</select></Field><Field label="负责人 Agent"><select name="owner_agent_id"><option value="">暂不指定 Agent</option>{snapshot.agents.map((agent) => <option key={agent.id} value={agent.id}>{agent.display_name}</option>)}</select></Field><Field label="验收标准（每行一项）"><textarea name="acceptance_criteria" required rows={3} placeholder={"文档包含目标和范围\n关键风险经过评审"} /></Field><Field label="预算上限（预留，当前不执行计量）"><input name="budget_limit" type="number" min="0" placeholder="例如 1000" /></Field><button className="primary-button" disabled={busy}>＋ 创建任务</button></form></div>
            <div className="panel-card"><div className="panel-heading"><div><h2>全部任务</h2><p>{snapshot.tasks.length} 项工作 · 状态由领域状态机控制</p></div></div>
              {snapshot.tasks.length ? <div className="task-list">{snapshot.tasks.map((task) => <article className="task-card" key={task.id}><div className="task-main"><span className={`status-marker ${task.status}`} /><div className="grow"><div className="task-title">{task.title}</div><p>{task.description || "暂无描述"}</p><div className="task-meta"><span>{task.owner_agent_id ? agentById.get(task.owner_agent_id) || "Agent" : task.owner_role_id ? roleById.get(task.owner_role_id) || "岗位" : "未分配负责人"}</span><span>{task.acceptance_criteria.length} 项验收标准</span>{task.budget_limit !== null && task.budget_limit !== undefined && <span>预算上限 {task.budget_limit}</span>}</div></div><span className={`pill ${task.status}`}>{statusLabel[task.status] || task.status}</span></div>
                <div className="task-actions">{task.status === "backlog" && <button onClick={() => transitionTask(task, "ready")} disabled={busy}>进入待执行</button>}{task.status === "ready" && <button onClick={() => transitionTask(task, "running")} disabled={busy}>开始执行</button>}{task.status === "running" && <><button onClick={() => transitionTask(task, "review")} disabled={busy}>提交验收</button><button onClick={() => transitionTask(task, "blocked")} disabled={busy}>标记受阻</button></>}{task.status === "review" && <><button className="approve" onClick={() => transitionTask(task, "done")} disabled={busy}>验收通过</button><button onClick={() => transitionTask(task, "ready")} disabled={busy}>退回修改</button></>}{task.status === "blocked" && <button onClick={() => transitionTask(task, "ready")} disabled={busy}>解除阻塞</button>}{task.status === "failed" && <button onClick={() => transitionTask(task, "ready")} disabled={busy}>重新打开</button>}</div>
              </article>)}</div> : <div className="empty-state">还没有任务。创建任务时明确负责人和验收标准。</div>}
            </div>
          </>}

          {tab === "agents" && <>
            <SectionTitle eyebrow="AGENT REGISTRY" title="Agent 名册" detail="Agent 实例绑定岗位。当前阶段只登记配置，不启动模型或工具执行。" />
            <div className="panel-card form-card"><h2>登记 Agent 实例</h2>{snapshot.roles.length ? <form onSubmit={createAgent} className="goal-form"><Field label="实例名称"><input name="display_name" required placeholder="产品分析 Agent" /></Field><Field label="所属岗位"><select name="role_id" required>{snapshot.roles.map((role) => <option key={role.id} value={role.id}>{role.name}</option>)}</select></Field><Field label="模型提供方"><input name="provider" placeholder="openai / anthropic / local" /></Field><Field label="模型名称"><input name="model" placeholder="模型 ID" /></Field><button className="primary-button" disabled={busy}>＋ 登记 Agent</button></form> : <div className="empty-state">请先在「组织与岗位」中定义岗位，再登记 Agent。</div>}</div>
            <div className="agent-directory-toolbar"><div><strong>{snapshot.agents.length} 个已登记 Agent</strong><span>按岗位查看身份、职责范围与 Registry 状态</span></div></div>
            <div className="agent-directory-grid">{snapshot.agents.map((agent) => {
              const role = snapshot.roles.find((item) => item.id === agent.role_id);
              const department = snapshot.departments.find((item) => item.id === role?.department_id);
              return <AgentIdentityCard key={agent.id} name={agent.display_name} roleName={role?.name || "未绑定岗位"} departmentName={department?.name} responsibility={role?.responsibility} riskCeiling={role?.risk_ceiling} provider={agent.provider} model={agent.model} status={agent.status} capabilities={snapshot.capabilities[agent.id] || []} capabilityLoadError={snapshot.capabilityErrors[agent.id] || false} capabilityLoading={snapshot.capabilityLoadingByAgent[agent.id] ?? snapshot.capabilityLoading} />;
            })}</div>
            {!snapshot.agents.length && <div className="empty-state">Agent 名册还是空的。</div>}
          </>}
          <footer className="footer-note">OrgOS · 组织事实与业务状态以 PostgreSQL 为准 · Agent 执行受风险审批与运行策略约束</footer>
        </div>
      </section>
    </main>
  );
}
