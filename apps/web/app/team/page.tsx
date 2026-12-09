"use client";

import Link from "next/link";
import { FormEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AgentWorkStatus } from "../../components/agent-work-status";
import { Icon } from "../../components/icon";
import { OrganizationSwitcher } from "../../components/organization-switcher";
import { Field, Notices, PageHeader, SegmentedTabs } from "../../components/page-parts";
import { SideDrawer } from "../../components/side-drawer";
import { StatusBadge } from "../../components/status-badge";
import { WorkbenchShell } from "../../components/workbench-shell";
import { apiJson, errorMessage, postJson } from "../../lib/api";
import { patchQuery, readQueryParam, useOrganizations } from "../../lib/use-organizations";

type Department = { id: string; name: string; slug: string };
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
type SkillItem = {
  candidate_id: string;
  experience_id: string;
  source_agent_id: string;
  display_name: string;
  purpose: string;
  candidate_status: string;
  revision: number;
  evaluation_status?: string | null;
  release_version?: string | null;
  release_state?: string | null;
};
type CapabilitiesSummary = {
  counts: {
    experiences_total: number;
    published_skills: number;
    ready_to_enable: number;
    in_pipeline: number;
  };
  published_skills: SkillItem[];
  ready_to_enable: SkillItem[];
  in_pipeline: SkillItem[];
};
type TeamTab = "agents" | "skills";
type ActiveDrawer = null | "role" | "agent";

const riskLabels: Record<string, string> = {
  low: "低风险",
  medium: "中风险",
  high: "高风险",
  critical: "关键风险",
};

export default function TeamAndSkillsPage() {
  const { organizations, orgId, setOrgId, loading: orgsLoading, error: orgsError } = useOrganizations();
  const loadSeq = useRef(0);

  const [tab, setTab] = useState<TeamTab>("agents");
  const [drawer, setDrawer] = useState<ActiveDrawer>(null);
  const [drawerError, setDrawerError] = useState("");
  const [showAdvancedModel, setShowAdvancedModel] = useState(false);

  const [departments, setDepartments] = useState<Department[]>([]);
  const [roles, setRoles] = useState<Role[]>([]);
  const [agents, setAgents] = useState<Agent[]>([]);
  const [capSummary, setCapSummary] = useState<CapabilitiesSummary | null>(null);
  const [inboxCount, setInboxCount] = useState<number | null>(null);

  const [busy, setBusy] = useState(false);
  const [enablingId, setEnablingId] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => {
    const requested = readQueryParam("tab");
    if (requested === "skills" || requested === "agents") setTab(requested);
  }, []);

  const switchTab = (next: TeamTab) => {
    setTab(next);
    patchQuery({ tab: next === "agents" ? null : next });
  };

  const refresh = useCallback(async (id: string) => {
    if (!id) return;
    const seq = ++loadSeq.current;
    const root = `/organizations/${id}`;
    const [depts, roleRows, agentRows, caps, inbox] = await Promise.all([
      apiJson<Department[]>(`${root}/departments`),
      apiJson<Role[]>(`${root}/roles`),
      apiJson<Agent[]>(`${root}/agents`),
      apiJson<CapabilitiesSummary>(`${root}/capabilities/summary`).catch(() => null),
      apiJson<{ summary: { total: number } }>(`${root}/operations/inbox?limit=1&offset=0`).catch(() => null),
    ]);
    if (seq !== loadSeq.current) return;
    setDepartments(depts);
    setRoles(roleRows);
    setAgents(agentRows);
    setCapSummary(caps);
    setInboxCount(inbox ? inbox.summary.total : null);
  }, []);

  useEffect(() => {
    setDepartments([]);
    setRoles([]);
    setAgents([]);
    setCapSummary(null);
    setDrawer(null);
    setDrawerError("");
    setError("");
    setNotice("");
    if (!orgId) return;
    refresh(orgId).catch((cause) => setError(errorMessage(cause, "团队数据加载失败")));
  }, [orgId, refresh]);

  const roleById = useMemo(() => new Map(roles.map((r) => [r.id, r])), [roles]);
  const deptById = useMemo(() => new Map(departments.map((d) => [d.id, d])), [departments]);

  async function createRole(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const formEl = event.currentTarget;
    const form = new FormData(formEl);
    setBusy(true);
    setDrawerError("");
    try {
      await postJson(`/organizations/${orgId}/roles`, {
        name: form.get("name"),
        responsibility: form.get("responsibility"),
        risk_ceiling: form.get("risk_ceiling") || "medium",
      });
      await refresh(orgId);
      formEl.reset();
      setDrawer(null);
      setNotice("岗位已添加（编码已自动生成）");
    } catch (cause) {
      setDrawerError(errorMessage(cause, "创建岗位失败"));
    } finally {
      setBusy(false);
    }
  }

  async function createAgent(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const formEl = event.currentTarget;
    const form = new FormData(formEl);
    setBusy(true);
    setDrawerError("");
    try {
      await postJson(`/organizations/${orgId}/agents`, {
        display_name: form.get("display_name"),
        role_id: form.get("role_id"),
        provider: form.get("provider") || null,
        model: form.get("model") || null,
      });
      await refresh(orgId);
      formEl.reset();
      setDrawer(null);
      setShowAdvancedModel(false);
      setNotice("Agent 已加入团队");
    } catch (cause) {
      setDrawerError(errorMessage(cause, "创建 Agent 失败"));
    } finally {
      setBusy(false);
    }
  }

  async function enableSkill(item: SkillItem) {
    setEnablingId(item.candidate_id);
    setError("");
    setNotice("");
    try {
      await postJson(`/organizations/${orgId}/skill-candidates/${item.candidate_id}/one-click-enable`, {
        channel: "stable",
      });
      await refresh(orgId);
      setNotice(`已启用组织技能「${item.display_name}」`);
    } catch (cause) {
      setError(errorMessage(cause, "启用技能失败"));
    } finally {
      setEnablingId("");
    }
  }

  if (orgsLoading) return <main className="loading">正在加载 AI 团队…</main>;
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
      activePath="/team"
      title="AI 团队"
      inboxCount={inboxCount}
      workspaceSwitcher={
        <OrganizationSwitcher organizations={organizations} value={orgId} onChange={setOrgId} ariaLabel="切换公司" />
      }
      headerActions={
        <button
          type="button"
          className="icon-button"
          title="刷新数据"
          aria-label="刷新数据"
          onClick={() => void refresh(orgId)}
        >
          <Icon name="refresh" size={15} />
        </button>
      }
    >
      <main className="content">
        <PageHeader
          eyebrow="AUTONOMOUS TEAM & SKILLS"
          title="AI 团队"
          detail="系统会在执行目标时按需自动装配 Agent 并沉淀可复用技能；你也可以在这里自定义核心岗位或一键启用已通过评估的新技能。"
          actions={
            tab === "agents" ? (
              <>
                <button
                  type="button"
                  className="secondary-button compact"
                  onClick={() => {
                    setDrawerError("");
                    setDrawer("role");
                  }}
                >
                  ＋ 添加岗位
                </button>
                <button
                  type="button"
                  className="primary-button compact"
                  disabled={!roles.length}
                  onClick={() => {
                    setDrawerError("");
                    setDrawer("agent");
                  }}
                >
                  ＋ 添加 Agent
                </button>
              </>
            ) : (
              <Link className="secondary-button compact" href={`/capabilities?orgId=${encodeURIComponent(orgId)}`}>
                查看原始进化溯源 →
              </Link>
            )
          }
        />

        <SegmentedTabs
          label="AI 团队视图"
          value={tab}
          onChange={switchTab}
          tabs={[
            { id: "agents", label: "团队与岗位", count: agents.length },
            {
              id: "skills",
              label: "能力成长",
              count: (capSummary?.counts.ready_to_enable || 0) + (capSummary?.counts.published_skills || 0),
            },
          ]}
        />

        <Notices
          error={error || orgsError}
          notice={notice}
          onClearError={() => setError("")}
          onClearNotice={() => setNotice("")}
        />

        {tab === "agents" && (
          <div style={{ display: "grid", gap: 16 }}>
            <section className="panel-card">
              <div className="panel-heading">
                <div>
                  <h2>在岗 Agent</h2>
                  <p>{agents.length} 个实例 · 缺编时系统执行任务会自动按需装配最小权限 Agent</p>
                </div>
              </div>
              {agents.length ? (
                <div className="agent-work-grid">
                  {agents.map((agent) => {
                    const role = roleById.get(agent.role_id);
                    const dept = role?.department_id ? deptById.get(role.department_id) : undefined;
                    return (
                      <article className="agent-work-card" key={agent.id}>
                        <span className="agent-work-avatar" aria-hidden="true">
                          {agent.display_name.slice(0, 1).toUpperCase()}
                        </span>
                        <div className="agent-work-copy">
                          <strong>{agent.display_name}</strong>
                          <small>
                            {role?.name || "通用执行岗"}
                            {dept ? ` · ${dept.name}` : ""}
                            {role ? ` · ${riskLabels[role.risk_ceiling] || role.risk_ceiling}` : ""}
                          </small>
                        </div>
                        <AgentWorkStatus status={agent.status} />
                      </article>
                    );
                  })}
                </div>
              ) : (
                <div className="empty-state">
                  当前尚未装配 Agent。无需手动配置——前往「指挥台」下达第一个目标，系统会自动为你装配团队。
                </div>
              )}
            </section>

            <section className="panel-card">
              <div className="panel-heading">
                <div>
                  <h2>岗位定义</h2>
                  <p>{roles.length} 个岗位 · 规划器会优先把任务分配给匹配岗位</p>
                </div>
              </div>
              {roles.length ? (
                <div className="role-directory">
                  {roles.map((role) => (
                    <article className="role-directory-card" key={role.id}>
                      <div className="role-directory-top">
                        <span className="role-icon" aria-hidden="true">◇</span>
                        <StatusBadge
                          status={role.risk_ceiling}
                          label={riskLabels[role.risk_ceiling] || role.risk_ceiling}
                        />
                      </div>
                      <h3>{role.name}</h3>
                      <p>{role.responsibility}</p>
                    </article>
                  ))}
                </div>
              ) : (
                <div className="empty-state">尚无自定义岗位。按需点击右上角「＋ 添加岗位」，或交给系统自动装配。</div>
              )}
            </section>
          </div>
        )}

        {tab === "skills" && (
          <div style={{ display: "grid", gap: 16 }}>
            <section className="metric-grid">
              <article className="metric-card">
                <span>已启用技能</span>
                <strong>{capSummary?.counts.published_skills ?? 0}</strong>
                <small>正式沉淀的组织能力</small>
              </article>
              <article className="metric-card">
                <span>待一键启用</span>
                <strong>{capSummary?.counts.ready_to_enable ?? 0}</strong>
                <small>已通过后台沙箱评估与报告校验</small>
              </article>
              <article className="metric-card">
                <span>后台自动进化中</span>
                <strong>{capSummary?.counts.in_pipeline ?? 0}</strong>
                <small>自动评估与打分流水线</small>
              </article>
              <article className="metric-card">
                <span>累计沉淀经验</span>
                <strong>{capSummary?.counts.experiences_total ?? 0}</strong>
                <small>来自真实任务交付</small>
              </article>
            </section>

            <section className="panel-card">
              <div className="panel-heading">
                <div>
                  <h2>推荐启用的新技能</h2>
                  <p>后台已完成经验提取、质量打分、沙箱评估与不可变报告生成，你只需一键确认启用</p>
                </div>
              </div>
              {capSummary && capSummary.ready_to_enable.length > 0 ? (
                <div style={{ display: "grid", gap: 12 }}>
                  {capSummary.ready_to_enable.map((item) => (
                    <article className="skill-ready-card" key={item.candidate_id}>
                      <div>
                        <h3>{item.display_name}</h3>
                        <p>{item.purpose}</p>
                      </div>
                      <button
                        type="button"
                        className="primary-button compact"
                        disabled={enablingId === item.candidate_id}
                        onClick={() => void enableSkill(item)}
                      >
                        {enablingId === item.candidate_id ? "启用中…" : "一键启用技能"}
                      </button>
                    </article>
                  ))}
                </div>
              ) : (
                <div className="empty-state">
                  当前没有待启用的新技能。随着目标不断交付，后台会自动提炼并通过沙箱验证后推送到这里。
                </div>
              )}
            </section>

            <section className="panel-card">
              <div className="panel-heading">
                <div>
                  <h2>已启用的组织技能</h2>
                  <p>经过治理审批并发布至 stable 通道的不可变能力版本</p>
                </div>
              </div>
              {capSummary && capSummary.published_skills.length > 0 ? (
                <div className="record-list">
                  {capSummary.published_skills.map((item) => (
                    <article className="record" key={item.candidate_id}>
                      <div className="record-top">
                        <span>v{item.release_version || "1.0.0"}</span>
                        <StatusBadge status="done" label="已启用" />
                      </div>
                      <h3>{item.display_name}</h3>
                      <p>{item.purpose}</p>
                    </article>
                  ))}
                </div>
              ) : (
                <div className="empty-state">还没有已启用的组织技能。</div>
              )}
            </section>
          </div>
        )}
      </main>

      <SideDrawer
        open={drawer === "role"}
        onClose={() => setDrawer(null)}
        size="sm"
        eyebrow="ADD ROLE"
        title="添加岗位"
        subtitle="只需填写岗位名称与核心职责，编码将自动生成。"
        busy={busy}
        footer={
          <>
            <button type="button" className="secondary-button" disabled={busy} onClick={() => setDrawer(null)}>取消</button>
            <button type="submit" form="team-create-role" className="primary-button" disabled={busy}>
              {busy ? "保存中…" : "保存岗位"}
            </button>
          </>
        }
      >
        <Notices error={drawerError} onClearError={() => setDrawerError("")} />
        <form id="team-create-role" onSubmit={createRole} className="drawer-form-grid">
          <Field label="岗位名称"><input autoFocus name="name" required placeholder="例如：产品增长负责人" /></Field>
          <Field label="核心职责"><textarea name="responsibility" required rows={3} placeholder="负责什么目标和交付物？" /></Field>
          <Field label="允许的风险上限">
            <select name="risk_ceiling" defaultValue="medium">
              <option value="low">低风险</option>
              <option value="medium">中风险（推荐）</option>
              <option value="high">高风险（仍需执行审批）</option>
              <option value="critical">关键风险</option>
            </select>
          </Field>
        </form>
      </SideDrawer>

      <SideDrawer
        open={drawer === "agent"}
        onClose={() => setDrawer(null)}
        size="sm"
        eyebrow="ADD AGENT"
        title="添加 Agent"
        subtitle="默认继承本机全局统一的大模型配置。"
        busy={busy}
        footer={
          <>
            <button type="button" className="secondary-button" disabled={busy} onClick={() => setDrawer(null)}>取消</button>
            <button type="submit" form="team-create-agent" className="primary-button" disabled={busy}>
              {busy ? "保存中…" : "加入团队"}
            </button>
          </>
        }
      >
        <Notices error={drawerError} onClearError={() => setDrawerError("")} />
        <form id="team-create-agent" onSubmit={createAgent} className="drawer-form-grid">
          <Field label="Agent 名称"><input autoFocus name="display_name" required placeholder="例如：增长策略 Agent" /></Field>
          <Field label="所属岗位">
            <select name="role_id" required>
              {roles.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}
            </select>
          </Field>
          <button
            type="button"
            className="text-button"
            onClick={() => setShowAdvancedModel((v) => !v)}
          >
            {showAdvancedModel ? "收起独立模型覆盖" : "高级：单独指定模型（可选）"}
          </button>
          {showAdvancedModel && (
            <>
              <Field label="模型提供方"><input name="provider" placeholder="留空使用全局配置" /></Field>
              <Field label="模型名称"><input name="model" placeholder="留空使用全局配置" /></Field>
            </>
          )}
        </form>
      </SideDrawer>
    </WorkbenchShell>
  );
}
