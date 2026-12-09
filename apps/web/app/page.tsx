"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { FormEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AgentWorkStatus } from "../components/agent-work-status";
import { Icon } from "../components/icon";
import { OrganizationSwitcher } from "../components/organization-switcher";
import { Field, Notices, PageHeader } from "../components/page-parts";
import { StatusBadge } from "../components/status-badge";
import { WorkbenchShell } from "../components/workbench-shell";
import { apiJson, errorMessage, postJson } from "../lib/api";
import { readQueryParam, useOrganizations } from "../lib/use-organizations";

type Department = { id: string; name: string };
type Role = { id: string; name: string };
type Agent = { id: string; display_name: string; role_id: string; model?: string | null; status: string };
type Goal = { id: string; title: string; description: string; status: string };
type Task = {
  id: string;
  title: string;
  status: string;
  owner_role_id?: string | null;
  owner_agent_id?: string | null;
  acceptance_criteria: string[];
};
type InboxItem = {
  id: string;
  priority: "critical" | "high" | "normal" | "low";
  title: string;
  description: string;
  href: string;
  action_label: string;
};
type InboxPage = {
  items: InboxItem[];
  summary: { total: number; is_complete: boolean };
};

type Snapshot = {
  departments: Department[];
  roles: Role[];
  agents: Agent[];
  goals: Goal[];
  tasks: Task[];
  inbox: InboxItem[];
  inboxTotal: number | null;
  inboxComplete: boolean;
};

const emptySnapshot: Snapshot = {
  departments: [],
  roles: [],
  agents: [],
  goals: [],
  tasks: [],
  inbox: [],
  inboxTotal: null,
  inboxComplete: true,
};

const statusLabel: Record<string, string> = {
  backlog: "待分派",
  ready: "待执行",
  running: "执行中",
  blocked: "受阻",
  review: "待验收",
  done: "已完成",
  failed: "失败",
  cancelled: "已取消",
};

const priorityLabel: Record<string, string> = {
  critical: "紧急",
  high: "高",
  normal: "普通",
  low: "低",
};

export default function Home() {
  const router = useRouter();
  const { organizations, orgId, setOrgId, loading: orgsLoading, error: orgsError, reload: reloadOrgs } = useOrganizations();
  const loadSeq = useRef(0);

  const [snapshot, setSnapshot] = useState<Snapshot>(emptySnapshot);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [orgName, setOrgName] = useState("");
  const [orgSlug, setOrgSlug] = useState("");
  const [orgDescription, setOrgDescription] = useState("");

  // Preserve legacy `/?tab=...` deep links by redirecting to their converged routes.
  useEffect(() => {
    const requestedTab = readQueryParam("tab");
    const requestedOrg = readQueryParam("orgId");
    const qs = (extra?: Record<string, string>) => {
      const p = new URLSearchParams(extra || {});
      if (requestedOrg) p.set("orgId", requestedOrg);
      const s = p.toString();
      return s ? `?${s}` : "";
    };
    if (requestedTab === "goals") router.replace(`/planning${qs({ tab: "goals" })}`);
    else if (requestedTab === "tasks") router.replace(`/tasks${qs()}`);
    else if (requestedTab === "organization") router.replace(`/organization${qs()}`);
    else if (requestedTab === "agents") router.replace(`/organization${qs({ tab: "agents" })}`);
  }, [router]);

  const refreshSnapshot = useCallback(async (id: string) => {
    const seq = ++loadSeq.current;
    if (!id) {
      setSnapshot(emptySnapshot);
      return;
    }
    const root = `/organizations/${id}`;
    const [departments, roles, agents, goals, tasks, inboxPage] = await Promise.all([
      apiJson<Department[]>(`${root}/departments`),
      apiJson<Role[]>(`${root}/roles`),
      apiJson<Agent[]>(`${root}/agents`),
      apiJson<Goal[]>(`${root}/goals`),
      apiJson<Task[]>(`${root}/tasks`),
      apiJson<InboxPage>(`${root}/operations/inbox?limit=5&offset=0`).catch(() => null),
    ]);
    if (seq !== loadSeq.current) return;
    setSnapshot({
      departments,
      roles,
      agents,
      goals,
      tasks,
      inbox: inboxPage?.items || [],
      inboxTotal: inboxPage ? inboxPage.summary.total : null,
      inboxComplete: inboxPage ? inboxPage.summary.is_complete : true,
    });
  }, []);

  useEffect(() => {
    setSnapshot(emptySnapshot);
    setError("");
    if (!orgId) return;
    refreshSnapshot(orgId).catch((cause) => setError(errorMessage(cause, "组织概览加载失败")));
  }, [orgId, refreshSnapshot]);

  const selectedOrg = organizations.find((item) => item.id === orgId);
  const completedTasks = snapshot.tasks.filter((item) => item.status === "done").length;
  const activeTasks = snapshot.tasks.filter((item) => ["ready", "running", "review"].includes(item.status)).length;
  const progress = snapshot.tasks.length ? Math.round((completedTasks / snapshot.tasks.length) * 100) : 0;
  const roleById = useMemo(() => new Map(snapshot.roles.map((item) => [item.id, item.name])), [snapshot.roles]);
  const agentById = useMemo(() => new Map(snapshot.agents.map((item) => [item.id, item.display_name])), [snapshot.agents]);

  async function createOrganization(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const item = await postJson<{ id: string }>("/organizations", {
        name: orgName,
        slug: orgSlug,
        description: orgDescription || null,
      });
      await reloadOrgs(item.id);
      setOrgName("");
      setOrgSlug("");
      setOrgDescription("");
      setNotice("公司已创建");
    } catch (cause) {
      setError(errorMessage(cause));
    } finally {
      setBusy(false);
    }
  }

  if (orgsLoading) {
    return (
      <main className="loading">
        <div className="loading-inner">
          <img src="/orgos-logo.png" alt="OrgOS" className="onboarding-logo" />
          <span>正在连接 OrgOS…</span>
        </div>
      </main>
    );
  }

  if (!organizations.length) {
    return (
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
            <button type="submit" className="primary-button" disabled={busy}>{busy ? "创建中…" : "创建公司 →"}</button>
          </form>
          <Notices error={error || orgsError} onClearError={() => setError("")} />
        </div>
      </main>
    );
  }

  const quickStartSteps = [
    { done: snapshot.roles.length > 0, title: "定义组织与岗位", detail: "建立部门和职责边界", href: "/organization", action: "设置组织" },
    { done: snapshot.agents.length > 0, title: "登记 Agent 与能力", detail: "将 Agent 绑定岗位并验证能力", href: "/organization?tab=agents", action: "管理 Agent" },
    { done: snapshot.goals.length > 0, title: "创建经营目标", detail: "明确预期结果并生成 AI 计划", href: "/planning?tab=goals", action: "创建目标" },
    { done: snapshot.tasks.length > 0, title: "分派并推进任务", detail: "确认负责人、启动执行与验收", href: "/tasks", action: "打开任务" },
  ];
  const completedSteps = quickStartSteps.filter((s) => s.done).length;

  return (
    <WorkbenchShell
      activePath="/"
      title={selectedOrg?.name || "总览"}
      workspaceSwitcher={<OrganizationSwitcher organizations={organizations} value={orgId} onChange={setOrgId} ariaLabel="切换公司" />}
      headerActions={
        <>
          <span className="connection"><i />API 已连接</span>
          <button type="button" className="icon-button" title="刷新数据" aria-label="刷新数据" onClick={() => void refreshSnapshot(orgId)}>
            <Icon name="refresh" size={15} />
          </button>
        </>
      }
    >
      <main className="content">
        <Notices error={error || orgsError} notice={notice} onClearError={() => setError("")} onClearNotice={() => setNotice("")} />

        <PageHeader
          eyebrow="COMPANY COMMAND CENTER"
          title="总览"
          detail="从经营目标到 Agent 执行，集中掌握组织进展与待处理事项。"
          actions={<Link className="primary-button compact" href="/planning?tab=goals">＋ 新建目标</Link>}
        />

        {completedSteps < 4 && (
          <section className="panel-card" style={{ marginBottom: 16 }}>
            <div className="panel-heading">
              <div><h2>快速开始</h2><p>完成以下 4 步，让你的 AI 公司从组织架构走向受控执行。</p></div>
              <StatusBadge status="neutral" label={`${completedSteps}/4 已完成`} />
            </div>
            <div className="quick-start-grid">
              {quickStartSteps.map((step, index) => (
                <div className="quick-start-step" key={step.href}>
                  <div className="quick-start-step-top">
                    <span className={step.done ? "quick-start-number done" : "quick-start-number"}>{step.done ? "✓" : index + 1}</span>
                    <StatusBadge status={step.done ? "done" : "neutral"} label={step.done ? "已完成" : "待完成"} />
                  </div>
                  <strong>{step.title}</strong>
                  <small>{step.detail}</small>
                  <Link className="text-button" href={step.href}>{step.action} →</Link>
                </div>
              ))}
            </div>
          </section>
        )}

        <div className="metric-grid">
          <div className="metric-card"><span>经营目标</span><strong>{snapshot.goals.length}</strong><small>已登记目标</small></div>
          <div className="metric-card"><span>任务总数</span><strong>{snapshot.tasks.length}</strong><small>{activeTasks} 项正在推进</small></div>
          <div className="metric-card"><span>已完成任务</span><strong>{completedTasks}</strong><small>任务完成率 {progress}%</small></div>
          <div className="metric-card">
            <span>待处理事项</span>
            <strong>{snapshot.inboxTotal ?? "—"}</strong>
            <small>{snapshot.inboxComplete ? "审批、异常与待分派汇总" : "部分来源已截断"}</small>
          </div>
        </div>

        <section className="panel-card" style={{ marginBottom: 16 }}>
          <div className="panel-heading">
            <div><h2>待处理事项</h2><p>按优先级聚合审批、分派、异常与恢复事项</p></div>
            <Link className="text-button" href="/operations">全部待办 →</Link>
          </div>
          {!snapshot.inboxComplete && (
            <div className="alert warning"><span>部分事项来源达到单类上限，请前往「待办」页筛选查看完整列表。</span></div>
          )}
          {snapshot.inbox.length ? (
            <div className="inbox-list">
              {snapshot.inbox.map((item) => (
                <article className="inbox-item" key={item.id}>
                  <span className={`priority-dot ${item.priority}`} aria-hidden="true" />
                  <div className="inbox-main">
                    <h3>{item.title}</h3>
                    <p>{item.description}</p>
                  </div>
                  <div className="inbox-action">
                    <StatusBadge status={item.priority} label={priorityLabel[item.priority] || item.priority} tone={item.priority === "low" ? "neutral" : undefined} />
                    <Link href={item.href}>{item.action_label} →</Link>
                  </div>
                </article>
              ))}
            </div>
          ) : (
            <div className="empty-state">当前没有待处理事项，组织运行平稳。</div>
          )}
        </section>

        <section className="panel-card agent-work-panel">
          <div className="panel-heading">
            <div><h2>Agent 工作状态</h2><p>已登记 Agent 的岗位归属与 Registry 状态</p></div>
            <Link className="text-button" href="/organization?tab=agents">管理 Agent →</Link>
          </div>
          {snapshot.agents.length ? (
            <div className="agent-work-grid">
              {snapshot.agents.slice(0, 6).map((agent) => (
                <article className="agent-work-card" key={agent.id}>
                  <span className="agent-work-avatar" aria-hidden="true">✳</span>
                  <div className="agent-work-copy">
                    <strong>{agent.display_name}</strong>
                    <small>{roleById.get(agent.role_id) || "未绑定岗位"}{agent.model ? ` · ${agent.model}` : ""}</small>
                  </div>
                  <AgentWorkStatus status={agent.status} />
                </article>
              ))}
            </div>
          ) : (
            <div className="empty-state">还没有登记 Agent。先在「组织与 Agent」定义岗位并登记实例。</div>
          )}
          <p className="agent-status-note">状态来自 Agent Registry 的 status 字段（非实时运行心跳）。实时运行与工具调用请在「执行」页查看。</p>
        </section>

        <div className="overview-grid">
          <section className="panel-card">
            <div className="panel-heading">
              <div><h2>经营目标</h2><p>当前公司希望实现的结果</p></div>
              <Link className="text-button" href="/planning?tab=goals">查看全部 →</Link>
            </div>
            {snapshot.goals.length ? (
              snapshot.goals.slice(0, 4).map((goal) => (
                <div className="goal-row" key={goal.id}>
                  <div className="goal-icon" aria-hidden="true">◎</div>
                  <div className="grow"><strong>{goal.title}</strong><small>{goal.description}</small></div>
                  <StatusBadge status={goal.status} label={goal.status} />
                </div>
              ))
            ) : (
              <div className="empty-state">还没有经营目标。先定义公司要达成的结果。</div>
            )}
          </section>

          <section className="panel-card">
            <div className="panel-heading">
              <div><h2>任务进展</h2><p>{snapshot.departments.length} 个部门 · {snapshot.roles.length} 个岗位 · {snapshot.agents.length} 个 Agent</p></div>
              <Link className="text-button" href="/tasks">打开任务 →</Link>
            </div>
            <div className="progress-wrap">
              <div className="progress-label"><span>完成进度</span><strong>{progress}%</strong></div>
              <div className="progress-track"><div style={{ width: `${progress}%` }} /></div>
            </div>
            <div className="mini-stats">
              <div><strong>{activeTasks}</strong><span>推进中</span></div>
              <div><strong>{snapshot.tasks.filter((t) => t.status === "blocked").length}</strong><span>受阻</span></div>
              <div><strong>{completedTasks}</strong><span>已完成</span></div>
            </div>
          </section>
        </div>

        <section className="panel-card">
          <div className="panel-heading">
            <div><h2>最近任务</h2><p>点击任务进入详情完成分派、执行或验收</p></div>
            <Link className="text-button" href="/tasks">全部任务 →</Link>
          </div>
          {snapshot.tasks.length ? (
            <div className="table-wrap">
              <table>
                <thead><tr><th>任务</th><th>负责人</th><th>状态</th><th>验收标准</th></tr></thead>
                <tbody>
                  {snapshot.tasks.slice(0, 5).map((task) => (
                    <tr key={task.id}>
                      <td>
                        <Link href={`/tasks?orgId=${encodeURIComponent(orgId)}&selected=${encodeURIComponent(task.id)}`}>
                          <strong>{task.title}</strong>
                        </Link>
                      </td>
                      <td>{task.owner_agent_id ? agentById.get(task.owner_agent_id) || "Agent" : task.owner_role_id ? roleById.get(task.owner_role_id) || "岗位" : "未分配"}</td>
                      <td><StatusBadge status={task.status} label={statusLabel[task.status] || task.status} /></td>
                      <td>{task.acceptance_criteria.length} 项</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <div className="empty-state">任务将在这里汇总。先创建目标并生成计划，或直接在「任务」页新建。</div>
          )}
        </section>

        <footer className="footer-note">OrgOS · 组织事实与业务状态以 PostgreSQL 为准 · Agent 执行受风险审批与运行策略约束</footer>
      </main>
    </WorkbenchShell>
  );
}
