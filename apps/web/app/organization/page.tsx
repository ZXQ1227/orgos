"use client";

import Link from "next/link";
import { FormEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AgentWorkStatus } from "../../components/agent-work-status";
import { Icon } from "../../components/icon";
import { OrganizationSwitcher } from "../../components/organization-switcher";
import { Field, Notices, PageHeader, SegmentedTabs } from "../../components/page-parts";
import { useReasonDialog } from "../../components/reason-dialog";
import { StatusBadge } from "../../components/status-badge";
import { WorkbenchShell } from "../../components/workbench-shell";
import { apiJson, errorMessage, postJson } from "../../lib/api";
import { patchQuery, readQueryParam, useOrganizations } from "../../lib/use-organizations";

type Department = { id: string; name: string; slug: string; parent_id?: string | null };
type Role = { id: string; name: string; code: string; department_id?: string | null; responsibility: string; risk_ceiling: string };
type Agent = {
  id: string;
  display_name: string;
  role_id: string;
  provider?: string | null;
  model?: string | null;
  status: string;
  max_concurrency?: number;
  dispatch_enabled?: boolean;
};
type Capability = { id: string; code: string; proficiency: number; verified: boolean; status: string; evidence?: string | null };
type TaskLoadItem = { id: string; status: string; owner_agent_id?: string | null };
type OrgTab = "structure" | "agents";

const riskLabels: Record<string, string> = {
  low: "低风险",
  medium: "中风险",
  high: "高风险",
  critical: "关键风险",
};
const activeTaskStatuses = new Set(["backlog", "ready", "running", "review", "blocked"]);

export default function OrganizationPage() {
  const { organizations, orgId, setOrgId, loading: orgsLoading, error: orgsError } = useOrganizations();
  const { open: openDialog, dialog } = useReasonDialog();
  const loadSeq = useRef(0);

  const [tab, setTab] = useState<OrgTab>("structure");
  const [departments, setDepartments] = useState<Department[]>([]);
  const [roles, setRoles] = useState<Role[]>([]);
  const [agents, setAgents] = useState<Agent[]>([]);
  const [tasks, setTasks] = useState<TaskLoadItem[]>([]);
  const [capabilities, setCapabilities] = useState<Record<string, Capability[]>>({});
  const [capabilityErrors, setCapabilityErrors] = useState<Record<string, boolean>>({});
  const [capabilityLoadingByAgent, setCapabilityLoadingByAgent] = useState<Record<string, boolean>>({});
  const [capabilityLoading, setCapabilityLoading] = useState(false);

  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [showAgentForm, setShowAgentForm] = useState(false);
  const [showCapForm, setShowCapForm] = useState(false);
  const [capAgent, setCapAgent] = useState("");
  const [capCode, setCapCode] = useState("");
  const [capLevel, setCapLevel] = useState("3");
  const [capEvidence, setCapEvidence] = useState("");

  useEffect(() => {
    const requested = readQueryParam("tab");
    if (requested === "agents" || requested === "structure") setTab(requested);
  }, []);

  const switchTab = (next: OrgTab) => {
    setTab(next);
    patchQuery({ tab: next === "structure" ? null : next });
  };

  const refresh = useCallback(async (id: string) => {
    const seq = ++loadSeq.current;
    if (!id) return;
    const root = `/organizations/${id}`;
    const [nextDepartments, nextRoles, nextAgents, nextTasks] = await Promise.all([
      apiJson<Department[]>(`${root}/departments`),
      apiJson<Role[]>(`${root}/roles`),
      apiJson<Agent[]>(`${root}/agents`),
      apiJson<TaskLoadItem[]>(`${root}/tasks`),
    ]);
    if (seq !== loadSeq.current) return;
    setDepartments(nextDepartments);
    setRoles(nextRoles);
    setAgents(nextAgents);
    setTasks(nextTasks);
    setCapabilities({});
    setCapabilityErrors({});
    setCapabilityLoadingByAgent(Object.fromEntries(nextAgents.map((agent) => [agent.id, true])));
    setCapabilityLoading(nextAgents.length > 0);
    setCapAgent((current) => (current && nextAgents.some((a) => a.id === current) ? current : (nextAgents[0]?.id || "")));

    // Progressive bounded-concurrency capability loading so one failing Agent endpoint never blocks the directory.
    for (let index = 0; index < nextAgents.length; index += 6) {
      if (seq !== loadSeq.current) return;
      const batch = nextAgents.slice(index, index + 6);
      const entries = await Promise.all(
        batch.map(async (agent) => {
          try {
            const rows = await apiJson<Capability[]>(`${root}/agents/${agent.id}/capabilities`);
            return [agent.id, rows, false] as const;
          } catch {
            return [agent.id, [] as Capability[], true] as const;
          }
        }),
      );
      if (seq !== loadSeq.current) return;
      setCapabilities((prev) => ({ ...prev, ...Object.fromEntries(entries.map(([aId, rows]) => [aId, rows])) }));
      setCapabilityErrors((prev) => ({
        ...prev,
        ...Object.fromEntries(entries.filter(([, , failed]) => failed).map(([aId]) => [aId, true])),
      }));
      setCapabilityLoadingByAgent((prev) => ({
        ...prev,
        ...Object.fromEntries(entries.map(([aId]) => [aId, false])),
      }));
    }
    if (seq === loadSeq.current) setCapabilityLoading(false);
  }, []);

  useEffect(() => {
    setDepartments([]);
    setRoles([]);
    setAgents([]);
    setTasks([]);
    setCapabilities({});
    setCapabilityErrors({});
    setCapabilityLoadingByAgent({});
    setCapabilityLoading(false);
    setError("");
    setNotice("");
    if (!orgId) return;
    refresh(orgId).catch((cause) => setError(errorMessage(cause, "组织数据加载失败")));
  }, [orgId, refresh]);

  const roleById = useMemo(() => new Map(roles.map((r) => [r.id, r])), [roles]);
  const deptById = useMemo(() => new Map(departments.map((d) => [d.id, d])), [departments]);
  const loadByAgent = useMemo(() => {
    const counts: Record<string, number> = {};
    for (const task of tasks) {
      if (task.owner_agent_id && activeTaskStatuses.has(task.status)) {
        counts[task.owner_agent_id] = (counts[task.owner_agent_id] || 0) + 1;
      }
    }
    return counts;
  }, [tasks]);

  const capabilityOverview = useMemo(() => {
    const activeVerified = agents.flatMap((agent) =>
      (capabilities[agent.id] || [])
        .filter((cap) => cap.status === "active" && cap.verified)
        .map((cap) => ({ agent, cap })),
    );
    const pending = agents.reduce(
      (sum, agent) => sum + (capabilities[agent.id] || []).filter((c) => c.status === "active" && !c.verified).length,
      0,
    );
    const inactive = agents.reduce(
      (sum, agent) => sum + (capabilities[agent.id] || []).filter((c) => c.status !== "active").length,
      0,
    );
    const agentsWithVerified = new Set(activeVerified.map(({ agent }) => agent.id)).size;
    const byCode = new Map<string, Set<string>>();
    for (const { agent, cap } of activeVerified) {
      const owners = byCode.get(cap.code) || new Set<string>();
      owners.add(agent.id);
      byCode.set(cap.code, owners);
    }
    const capabilityRows = [...byCode.entries()]
      .map(([code, owners]) => ({ code, agentCount: owners.size }))
      .sort((a, b) => b.agentCount - a.agentCount || a.code.localeCompare(b.code))
      .slice(0, 8);

    const byDept = new Map<string, { name: string; agentIds: Set<string>; codes: Set<string> }>(
      departments.map((d) => [d.id, { name: d.name, agentIds: new Set<string>(), codes: new Set<string>() }]),
    );
    for (const { agent, cap } of activeVerified) {
      const role = roleById.get(agent.role_id);
      const dept = role?.department_id ? deptById.get(role.department_id) : undefined;
      const key = dept?.id || "__unassigned__";
      const entry = byDept.get(key) || { name: dept?.name || "未归属部门", agentIds: new Set<string>(), codes: new Set<string>() };
      entry.agentIds.add(agent.id);
      entry.codes.add(cap.code);
      byDept.set(key, entry);
    }
    const departmentRows = [...byDept.entries()]
      .map(([id, entry]) => ({ id, name: entry.name, agentCount: entry.agentIds.size, capabilityCount: entry.codes.size }))
      .sort((a, b) => b.capabilityCount - a.capabilityCount || a.name.localeCompare(b.name));

    return { verifiedCount: activeVerified.length, agentsWithVerified, pending, inactive, capabilityRows, departmentRows };
  }, [agents, capabilities, departments, roleById, deptById]);

  const dispatchableAgents = agents.filter((a) => (a.dispatch_enabled ?? true) && ["configured", "active"].includes(a.status)).length;
  const averageLoadPct = agents.length
    ? Math.round(
        (agents.reduce((sum, a) => sum + Math.min(1, (loadByAgent[a.id] || 0) / Math.max(1, a.max_concurrency ?? 1)), 0)
          / agents.length)
          * 100,
      )
    : 0;

  async function runAction(action: () => Promise<void>, success: string) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await action();
      setNotice(success);
    } catch (cause) {
      setError(errorMessage(cause));
    } finally {
      setBusy(false);
    }
  }

  async function createDepartment(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const formEl = event.currentTarget;
    const form = new FormData(formEl);
    await runAction(async () => {
      await postJson(`/organizations/${orgId}/departments`, {
        name: form.get("name"),
        slug: form.get("slug"),
        parent_id: form.get("parent_id") || null,
      });
      await refresh(orgId);
      formEl.reset();
    }, "部门已创建");
  }

  async function createRole(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const formEl = event.currentTarget;
    const form = new FormData(formEl);
    await runAction(async () => {
      await postJson(`/organizations/${orgId}/roles`, {
        name: form.get("name"),
        code: form.get("code"),
        department_id: form.get("department_id") || null,
        responsibility: form.get("responsibility"),
        risk_ceiling: form.get("risk_ceiling"),
        authority_scope: [],
      });
      await refresh(orgId);
      formEl.reset();
    }, "岗位已创建");
  }

  async function createAgent(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const formEl = event.currentTarget;
    const form = new FormData(formEl);
    await runAction(async () => {
      await postJson(`/organizations/${orgId}/agents`, {
        display_name: form.get("display_name"),
        role_id: form.get("role_id"),
        provider: form.get("provider") || null,
        model: form.get("model") || null,
      });
      await refresh(orgId);
      formEl.reset();
      setShowAgentForm(false);
    }, "Agent 实例已登记");
  }

  async function registerCapability(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!capAgent) return;
    await runAction(async () => {
      await postJson(`/organizations/${orgId}/agents/${capAgent}/capabilities`, {
        code: capCode.trim(),
        proficiency: Number(capLevel),
        evidence: capEvidence.trim() || null,
      });
      await refresh(orgId);
      setCapCode("");
      setCapLevel("3");
      setCapEvidence("");
      setShowCapForm(false);
    }, "能力已登记，等待人工验证后参与任务分派");
  }

  async function updateCapability(agentId: string, cap: Capability, patch: { proficiency: number; status: string; evidence: string | null }) {
    await runAction(async () => {
      await postJson(`/organizations/${orgId}/agents/${agentId}/capabilities/${cap.id}`, patch, "PATCH");
      await refresh(orgId);
    }, "能力信息已更新");
  }

  function requestCapabilityVerification(agent: Agent, cap: Capability, verified: boolean) {
    openDialog({
      title: verified ? `验证能力 · ${cap.code}` : `撤销能力验证 · ${cap.code}`,
      description: verified
        ? `验证通过后，${agent.display_name} 的「${cap.code}」（熟练度 ${cap.proficiency}/5）将参与任务调度匹配。`
        : `撤销验证后，${agent.display_name} 的「${cap.code}」将不再作为合格能力参与任务分派。`,
      confirmLabel: verified ? "确认验证通过" : "确认撤销验证",
      tone: verified ? "primary" : "danger",
      reasonLabel: verified ? "验证依据（必填）" : "撤销原因（必填）",
      reasonPlaceholder: verified ? "例如：已在近期任务交付物或评测记录中核实" : "说明为什么撤销该能力的已验证状态",
      onConfirm: async ({ reason }) => {
        await postJson(`/organizations/${orgId}/agents/${agent.id}/capabilities/${cap.id}/verification`, {
          verified,
          reason,
        });
        await refresh(orgId);
        setNotice(verified ? "能力验证通过" : "已撤销能力验证");
      },
    });
  }

  if (orgsLoading) return <main className="loading">正在加载组织与 Agent…</main>;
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
      activePath="/organization"
      workspaceSwitcher={<OrganizationSwitcher organizations={organizations} value={orgId} onChange={setOrgId} ariaLabel="切换公司" />}
      headerActions={
        <button type="button" className="icon-button" title="刷新数据" aria-label="刷新数据" onClick={() => void refresh(orgId)}>
          <Icon name="refresh" size={15} />
        </button>
      }
    >
      <main className="content">
        <PageHeader
          eyebrow="ORGANIZATION & AGENT DIRECTORY"
          title="组织与 Agent"
          detail="定义部门、岗位和风险边界，并在同一处管理 Agent 名册、负载容量与已验证能力。"
          actions={
            tab === "agents" ? (
              <>
                <button type="button" className="secondary-button compact" disabled={!agents.length} onClick={() => { setShowCapForm((v) => !v); setShowAgentForm(false); }}>
                  {showCapForm ? "收起能力登记" : "＋ 登记能力"}
                </button>
                <button type="button" className="primary-button compact" onClick={() => { setShowAgentForm((v) => !v); setShowCapForm(false); }}>
                  {showAgentForm ? "收起表单" : "＋ 登记 Agent"}
                </button>
              </>
            ) : undefined
          }
        />

        <SegmentedTabs
          label="组织与 Agent 视图"
          value={tab}
          onChange={switchTab}
          tabs={[
            { id: "structure", label: "组织架构", count: departments.length + roles.length },
            { id: "agents", label: "Agent 名册与能力", count: agents.length },
          ]}
        />

        <Notices error={error || orgsError} notice={notice} onClearError={() => setError("")} onClearNotice={() => setNotice("")} />

        {tab === "structure" && (
          <>
            <section className="panel-card org-capability-panel">
              <div className="panel-heading">
                <div>
                  <h2>组织能力分布</h2>
                  <p>基于 Agent Capability Registry 的已验证能力汇总，不代表岗位要求匹配度</p>
                </div>
                <button type="button" className="text-button" onClick={() => switchTab("agents")}>管理能力 →</button>
              </div>
              <div className="org-capability-metrics">
                <div><strong>{capabilityOverview.verifiedCount}</strong><span>有效已验证能力记录</span></div>
                <div><strong>{capabilityOverview.agentsWithVerified}/{agents.length}</strong><span>拥有已验证能力的 Agent</span></div>
                <div><strong>{capabilityOverview.pending}</strong><span>待验证记录</span></div>
                <div><strong>{capabilityOverview.inactive}</strong><span>已停用记录</span></div>
              </div>
              {Object.keys(capabilityErrors).length > 0 && (
                <p className="org-capability-warning">
                  {Object.keys(capabilityErrors).length} 个 Agent 的能力数据加载失败，当前汇总可能不完整，请刷新后重试。
                </p>
              )}
              <div className="org-capability-columns">
                <div>
                  <h3>能力分布</h3>
                  {capabilityOverview.capabilityRows.length ? capabilityOverview.capabilityRows.map((item) => (
                    <div className="org-capability-row" key={item.code}>
                      <span>{item.code}</span>
                      <div className="org-capability-bar">
                        <i style={{ width: `${agents.length ? (item.agentCount / agents.length) * 100 : 0}%` }} />
                      </div>
                      <small>{item.agentCount} 个 Agent</small>
                    </div>
                  )) : <div className="org-capability-empty">尚无有效且已验证的能力记录</div>}
                </div>
                <div>
                  <h3>部门能力覆盖</h3>
                  {capabilityOverview.departmentRows.length ? capabilityOverview.departmentRows.map((item) => (
                    <div className="org-department-capability" key={item.id}>
                      <strong>{item.name}</strong>
                      <span>{item.agentCount} 个 Agent · {item.capabilityCount} 种已验证能力</span>
                    </div>
                  )) : <div className="org-capability-empty">完成 Agent 能力登记与验证后，这里会汇总各部门的能力分布</div>}
                </div>
              </div>
              <p className="org-capability-footnote">
                {capabilityLoading
                  ? "正在加载 Agent 能力记录，统计结果会随数据返回逐步更新。"
                  : "统计口径：仅计入 status=active 且 verified=true 的能力；按 Agent 去重统计覆盖人数。当前岗位职责为文本字段，不用于计算岗位能力缺口或匹配分。"}
              </p>
            </section>

            <div className="two-column">
              <section className="panel-card">
                <div className="panel-heading"><div><h2>部门</h2><p>{departments.length} 个部门</p></div></div>
                <div className="department-grid">
                  {departments.map((dept) => {
                    const parent = dept.parent_id ? deptById.get(dept.parent_id) : undefined;
                    const departmentRoles = roles.filter((role) => role.department_id === dept.id);
                    return (
                      <article className="department-card" key={dept.id}>
                        <div className="department-card-icon" aria-hidden="true">▦</div>
                        <div className="department-card-copy">
                          <strong>{dept.name}</strong>
                          <small>{parent ? `隶属 ${parent.name}` : "一级部门"} · {dept.slug}</small>
                        </div>
                        <span className="department-count">{departmentRoles.length} 个岗位</span>
                      </article>
                    );
                  })}
                </div>
                {!departments.length && <div className="empty-state">还没有部门。</div>}
                <details className="inline-form">
                  <summary>＋ 添加部门</summary>
                  <form onSubmit={createDepartment} className="stack-form">
                    <Field label="部门名称"><input name="name" required placeholder="产品部" /></Field>
                    <Field label="标识"><input name="slug" required pattern="[a-z0-9]+(?:-[a-z0-9]+)*" placeholder="product" /></Field>
                    <Field label="上级部门">
                      <select name="parent_id">
                        <option value="">无（一级部门）</option>
                        {departments.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
                      </select>
                    </Field>
                    <button type="submit" className="primary-button" disabled={busy}>保存部门</button>
                  </form>
                </details>
              </section>

              <section className="panel-card">
                <div className="panel-heading"><div><h2>岗位</h2><p>{roles.length} 个岗位定义</p></div></div>
                <div className="role-directory">
                  {roles.map((role) => {
                    const department = role.department_id ? deptById.get(role.department_id) : undefined;
                    const assignedAgents = agents.filter((agent) => agent.role_id === role.id).length;
                    const responsibilityTags = role.responsibility.split(/[、，,；;。/|]+/).map((s) => s.trim()).filter(Boolean).slice(0, 4);
                    return (
                      <article className="role-directory-card" key={role.id}>
                        <div className="role-directory-top">
                          <span className="role-icon" aria-hidden="true">◇</span>
                          <StatusBadge status={role.risk_ceiling.toLowerCase()} label={riskLabels[role.risk_ceiling.toLowerCase()] || role.risk_ceiling} />
                        </div>
                        <h3>{role.name}</h3>
                        <div className="role-directory-department">{department?.name || "暂未归属部门"} · {role.code}</div>
                        <p>{role.responsibility}</p>
                        {responsibilityTags.length > 0 && (
                          <div className="agent-capability-tags">
                            {responsibilityTags.map((tag) => <span className="agent-capability-tag" key={tag}>{tag}</span>)}
                          </div>
                        )}
                        <div className="role-directory-foot">
                          <span>{assignedAgents} 个 Agent 已绑定</span>
                          <span>职责与风险边界</span>
                        </div>
                      </article>
                    );
                  })}
                </div>
                {!roles.length && <div className="empty-state">还没有岗位定义。</div>}
                <details className="inline-form">
                  <summary>＋ 添加岗位</summary>
                  <form onSubmit={createRole} className="stack-form">
                    <Field label="岗位名称"><input name="name" required placeholder="产品负责人" /></Field>
                    <Field label="岗位编码"><input name="code" required pattern="[a-z0-9_.-]+" placeholder="product_owner" /></Field>
                    <Field label="所属部门">
                      <select name="department_id">
                        <option value="">暂不归属</option>
                        {departments.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
                      </select>
                    </Field>
                    <Field label="核心职责"><textarea name="responsibility" required rows={2} placeholder="对产品目标和交付结果负责" /></Field>
                    <Field label="风险上限">
                      <select name="risk_ceiling">
                        <option value="low">低风险</option>
                        <option value="medium">中风险</option>
                        <option value="high">高风险</option>
                        <option value="critical">关键风险</option>
                      </select>
                    </Field>
                    <button type="submit" className="primary-button" disabled={busy}>保存岗位</button>
                  </form>
                </details>
              </section>
            </div>
          </>
        )}

        {tab === "agents" && (
          <>
            <section className="metric-grid">
              <article className="metric-card"><span>Agent 总数</span><strong>{agents.length}</strong><small>{dispatchableAgents} 个允许接收分派</small></article>
              <article className="metric-card"><span>平均负载率</span><strong>{averageLoadPct}%</strong><small>按未结束任务 / 并发容量计算</small></article>
              <article className="metric-card"><span>已验证能力</span><strong>{capabilityOverview.verifiedCount}</strong><small>参与任务调度匹配</small></article>
              <article className="metric-card"><span>待验证能力</span><strong>{capabilityOverview.pending}</strong><small>需人工验证后生效</small></article>
            </section>

            {showAgentForm && (
              <section className="panel-card form-card collapsible-form-card">
                <h2>登记 Agent 实例</h2>
                {roles.length ? (
                  <form onSubmit={createAgent} className="goal-form">
                    <Field label="实例名称"><input name="display_name" required placeholder="产品分析 Agent" /></Field>
                    <Field label="所属岗位">
                      <select name="role_id" required>
                        {roles.map((role) => <option key={role.id} value={role.id}>{role.name}</option>)}
                      </select>
                    </Field>
                    <Field label="模型提供方"><input name="provider" placeholder="openai / anthropic / local" /></Field>
                    <Field label="模型名称"><input name="model" placeholder="模型 ID" /></Field>
                    <button type="submit" className="primary-button" disabled={busy}>＋ 登记 Agent</button>
                  </form>
                ) : (
                  <div className="empty-state">
                    请先在「组织架构」中定义岗位，再登记 Agent。
                    <button type="button" className="text-button" onClick={() => switchTab("structure")}>前往定义岗位 →</button>
                  </div>
                )}
              </section>
            )}

            {showCapForm && (
              <section className="panel-card form-card collapsible-form-card">
                <h2>登记 Agent 能力</h2>
                <form className="goal-form" onSubmit={registerCapability}>
                  <Field label="Agent">
                    <select required value={capAgent} onChange={(e) => setCapAgent(e.target.value)}>
                      <option value="">选择 Agent</option>
                      {agents.map((a) => <option key={a.id} value={a.id}>{a.display_name}</option>)}
                    </select>
                  </Field>
                  <Field label="能力编码"><input required pattern="[a-z0-9_.-]+" value={capCode} onChange={(e) => setCapCode(e.target.value)} placeholder="research.synthesis" /></Field>
                  <Field label="熟练度（1～5）">
                    <select value={capLevel} onChange={(e) => setCapLevel(e.target.value)}>
                      {[1, 2, 3, 4, 5].map((n) => <option key={n} value={n}>{n} / 5</option>)}
                    </select>
                  </Field>
                  <Field label="证据或说明"><input value={capEvidence} onChange={(e) => setCapEvidence(e.target.value)} placeholder="项目交付、评测记录或人工评估依据" /></Field>
                  <button type="submit" className="primary-button" disabled={busy || !agents.length}>＋ 保存能力</button>
                </form>
              </section>
            )}

            {agents.length ? (
              <div className="agent-grid">
                {agents.map((agent) => {
                  const role = roleById.get(agent.role_id);
                  const department = role?.department_id ? deptById.get(role.department_id) : undefined;
                  const agentCaps = capabilities[agent.id] || [];
                  const capLoadFailed = capabilityErrors[agent.id] || false;
                  const capLoading = capabilityLoadingByAgent[agent.id] ?? capabilityLoading;
                  const activeLoad = loadByAgent[agent.id] || 0;
                  const maxConc = agent.max_concurrency ?? 1;
                  return (
                    <article className="panel-card capability-agent-card" key={agent.id}>
                      <div className="agent-card-top">
                        <div className="agent-avatar" aria-hidden="true">{agent.display_name.trim().slice(0, 1).toUpperCase() || "A"}</div>
                        <div className="agent-info">
                          <h2>{agent.display_name}</h2>
                          <p>
                            {role?.name || "未绑定岗位"}
                            {department ? ` · ${department.name}` : ""}
                            {role ? ` · 风险上限 ${riskLabels[role.risk_ceiling.toLowerCase()] || role.risk_ceiling}` : ""}
                          </p>
                          <div className="agent-model">
                            {agent.provider || "Provider 未配置"}{agent.model ? ` / ${agent.model}` : ""} · {agent.dispatch_enabled === false ? "已停用分派" : "允许分派"}
                          </div>
                        </div>
                        <div style={{ display: "flex", flexDirection: "column", alignItems: "flex-end", gap: 6 }}>
                          <AgentWorkStatus status={agent.status} />
                          <span className="agent-load-tag">{activeLoad}/{maxConc} 任务</span>
                        </div>
                      </div>

                      <div className="capability-list">
                        {capLoadFailed ? (
                          <div className="agent-capability-error">能力数据暂时无法加载，请刷新后重试</div>
                        ) : capLoading ? (
                          <div className="agent-capability-empty">能力记录加载中…</div>
                        ) : agentCaps.length ? (
                          agentCaps.map((cap) => (
                            <div className="capability-row" key={cap.id}>
                              <div className="capability-main">
                                <strong>{cap.code}</strong>
                                <StatusBadge
                                  status={cap.status !== "active" ? "inactive" : cap.verified ? "verified" : "pending_review"}
                                  label={cap.status !== "active" ? "已停用" : cap.verified ? "已验证" : "待验证"}
                                />
                                <small>
                                  熟练度 {cap.proficiency}/5{cap.evidence ? ` · ${cap.evidence}` : ""}
                                </small>
                              </div>
                              <div className="capability-actions">
                                <select
                                  aria-label={`修改 ${cap.code} 熟练度`}
                                  value={cap.proficiency}
                                  disabled={busy}
                                  onChange={(e) => void updateCapability(agent.id, cap, { proficiency: Number(e.target.value), status: cap.status, evidence: cap.evidence || null })}
                                >
                                  {[1, 2, 3, 4, 5].map((n) => <option key={n} value={n}>{n}/5</option>)}
                                </select>
                                <button
                                  type="button"
                                  className="secondary-button compact"
                                  disabled={busy}
                                  onClick={() => requestCapabilityVerification(agent, cap, !cap.verified)}
                                >
                                  {cap.verified ? "撤销验证" : "验证"}
                                </button>
                                <button
                                  type="button"
                                  className="secondary-button compact"
                                  disabled={busy}
                                  onClick={() => void updateCapability(agent.id, cap, { proficiency: cap.proficiency, status: cap.status === "active" ? "inactive" : "active", evidence: cap.evidence || null })}
                                >
                                  {cap.status === "active" ? "停用" : "启用"}
                                </button>
                              </div>
                            </div>
                          ))
                        ) : (
                          <div className="empty-state">尚未登记能力</div>
                        )}
                      </div>
                    </article>
                  );
                })}
              </div>
            ) : (
              <div className="empty-state">
                Agent 名册还是空的。{roles.length ? "点击右上角「＋ 登记 Agent」添加第一个实例。" : "请先在「组织架构」定义岗位。"}
              </div>
            )}
            <p className="agent-status-note">
              Agent 状态来自 Agent Registry 的 status 字段（非实时运行心跳）。只有经过人工验证且处于启用状态的能力才参与任务调度匹配。
            </p>
          </>
        )}

        <footer className="footer-note">OrgOS · 组织架构与能力登记受服务端策略约束 · 工具权限请前往「工具与授权」配置</footer>
      </main>
      {dialog}
    </WorkbenchShell>
  );
}
