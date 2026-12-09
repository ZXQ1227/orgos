"use client";

import Link from "next/link";
import { FormEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { DispatchPanel } from "../../components/dispatch-panel";
import { Icon } from "../../components/icon";
import { OrganizationSwitcher } from "../../components/organization-switcher";
import { Field, Notices, PageHeader } from "../../components/page-parts";
import { SideDrawer } from "../../components/side-drawer";
import { StatusBadge } from "../../components/status-badge";
import { WorkbenchShell } from "../../components/workbench-shell";
import { apiJson, errorMessage, postJson } from "../../lib/api";
import { patchQuery, readQueryParam, useOrganizations } from "../../lib/use-organizations";

type Goal = { id: string; title: string };
type Role = { id: string; name: string; risk_ceiling: string };
type Agent = { id: string; display_name: string };
type Requirement = { code: string; min_proficiency: number };
type Task = {
  id: string;
  title: string;
  description?: string | null;
  status: string;
  goal_id?: string | null;
  owner_role_id?: string | null;
  owner_agent_id?: string | null;
  acceptance_criteria: string[];
  risk_level: string;
  required_capabilities: Requirement[];
  budget_limit?: number | null;
};
type Run = {
  id: string;
  task_id: string;
  agent_id: string;
  status: string;
  created_at?: string | null;
  attempt_count?: number;
  total_cost_micros?: number | null;
};
type RuntimePolicy = { paused: boolean; pause_reason?: string | null };
type TimelineEvent = {
  id: string;
  type: string;
  event: string;
  occurred_at: string;
  actor_type?: string;
  actor_id?: string;
  status?: string;
  reference_id?: string | null;
  from_status?: string | null;
  to_status?: string | null;
  tool_code?: string;
  attempt?: number;
  episode?: number;
  evidence_hash?: string | null;
  error_code?: string | null;
  title?: string | null;
};
type TimelinePage = { items: TimelineEvent[]; limit: number; offset: number; has_more: boolean };

const timelineTypes = ["all", "audit", "dispatch", "run", "run_event", "tool_call", "recovery", "recovery_event", "deliverable"] as const;
const timelineLabels: Record<string, string> = {
  audit: "任务状态",
  dispatch: "分派",
  run: "Agent 执行",
  run_event: "运行事件",
  tool_call: "工具调用",
  recovery: "异常恢复",
  recovery_event: "恢复事件",
  deliverable: "交付物",
};
const timelineEventLabels: Record<string, string> = {
  "task.created": "任务创建",
  "task.status_changed": "任务状态变更",
  "deliverable.created": "提交交付物",
};

const statusMeta: Record<string, { label: string; hint: string }> = {
  backlog: { label: "待分派", hint: "任务尚未分派 Agent。直接在下方生成候选建议并人工确认分派。" },
  ready: { label: "待执行", hint: "任务已明确负责 Agent，可直接在此创建一次受控运行。" },
  running: { label: "执行中", hint: "Agent 正在处理任务，可前往执行页查看实时事件与工具调用。" },
  review: { label: "待验收", hint: "已有执行结果等待人工核对验收标准并决定通过或退回。" },
  blocked: { label: "受阻", hint: "任务当前受阻，排除阻塞后可重新放回待执行。" },
  done: { label: "已完成", hint: "任务已通过验收。" },
  failed: { label: "执行失败", hint: "最近一次执行失败，可在执行页检查原因、重试或重新放回待执行。" },
  cancelled: { label: "已取消", hint: "任务已取消，保留历史执行记录。" },
};
const runStatusLabel: Record<string, string> = {
  awaiting_approval: "待审批",
  queued: "排队中",
  running: "执行中",
  retry_wait: "等待重试",
  completed: "已完成",
  failed: "失败",
  unknown_outcome: "结果待核实",
  cancelled: "已取消",
  rejected: "已拒绝",
};
const riskLabels: Record<string, string> = { low: "低风险", medium: "中风险", high: "高风险", critical: "关键风险" };
const filters = ["all", "backlog", "ready", "running", "review", "blocked", "failed", "done"] as const;
type Filter = (typeof filters)[number];

function formatCost(micros: number | null | undefined) {
  return micros === null || micros === undefined ? "未计价" : `$${(micros / 1_000_000).toFixed(4)}`;
}

export default function TaskWorkspace() {
  const { organizations, orgId, setOrgId, loading: orgsLoading, error: orgsError } = useOrganizations();
  const requestSequence = useRef(0);
  const timelineSequence = useRef(0);

  const [goals, setGoals] = useState<Goal[]>([]);
  const [tasks, setTasks] = useState<Task[]>([]);
  const [roles, setRoles] = useState<Role[]>([]);
  const [agents, setAgents] = useState<Agent[]>([]);
  const [runs, setRuns] = useState<Run[]>([]);
  const [policy, setPolicy] = useState<RuntimePolicy | null>(null);
  const [selectedId, setSelectedId] = useState("");
  const [filter, setFilter] = useState<Filter>("all");
  const [query, setQuery] = useState("");
  const [showCreateForm, setShowCreateForm] = useState(false);
  const [createError, setCreateError] = useState("");

  const [taskTitle, setTaskTitle] = useState("");
  const [taskDescription, setTaskDescription] = useState("");
  const [taskGoalId, setTaskGoalId] = useState("");
  const [taskRoleId, setTaskRoleId] = useState("");
  const [taskRisk, setTaskRisk] = useState("low");
  const [taskCaps, setTaskCaps] = useState("");
  const [taskAcceptance, setTaskAcceptance] = useState("");
  const [taskBudget, setTaskBudget] = useState("");

  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const [timeline, setTimeline] = useState<TimelineEvent[]>([]);
  const [timelineLoading, setTimelineLoading] = useState(false);
  const [timelineError, setTimelineError] = useState("");
  const [timelineHasMore, setTimelineHasMore] = useState(false);
  const [timelineLoadingMore, setTimelineLoadingMore] = useState(false);
  const [timelineFilter, setTimelineFilter] = useState<(typeof timelineTypes)[number]>("all");

  useEffect(() => {
    const initialStatus = readQueryParam("status") as Filter;
    if (initialStatus && filters.includes(initialStatus)) setFilter(initialStatus);
    setQuery(readQueryParam("q"));
    setSelectedId(readQueryParam("selected") || readQueryParam("taskId"));
  }, []);

  const refresh = useCallback(async (organizationId: string, preferredTaskId?: string) => {
    if (!organizationId) return;
    const sequence = ++requestSequence.current;
    const root = `/organizations/${organizationId}`;
    const [nextTasks, nextRoles, nextAgents, nextRuns, nextGoals, nextPolicy] = await Promise.all([
      apiJson<Task[]>(`${root}/tasks`),
      apiJson<Role[]>(`${root}/roles`),
      apiJson<Agent[]>(`${root}/agents`),
      apiJson<Run[]>(`${root}/execution-runs?limit=200`),
      apiJson<Goal[]>(`${root}/goals`),
      apiJson<RuntimePolicy>(`${root}/runtime-policy`).catch(() => null),
    ]);
    if (sequence !== requestSequence.current) return;
    setTasks(nextTasks);
    setRoles(nextRoles);
    setAgents(nextAgents);
    setRuns(nextRuns);
    setGoals(nextGoals);
    setPolicy(nextPolicy);
    setSelectedId((current) => {
      const target = preferredTaskId || current;
      return target && nextTasks.some((task) => task.id === target) ? target : (nextTasks[0]?.id || "");
    });
  }, []);

  useEffect(() => {
    setTasks([]);
    setRoles([]);
    setAgents([]);
    setRuns([]);
    setGoals([]);
    setPolicy(null);
    setTimeline([]);
    setTimelineHasMore(false);
    setShowCreateForm(false);
    setCreateError("");
    setError("");
    setNotice("");
    if (!orgId) {
      setLoading(false);
      return;
    }
    setLoading(true);
    let active = true;
    refresh(orgId)
      .catch((cause) => { if (active) setError(errorMessage(cause, "加载任务失败")); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [orgId, refresh]);

  const roleMap = useMemo(() => new Map(roles.map((role) => [role.id, role.name])), [roles]);
  const agentMap = useMemo(() => new Map(agents.map((agent) => [agent.id, agent.display_name])), [agents]);
  const goalMap = useMemo(() => new Map(goals.map((goal) => [goal.id, goal.title])), [goals]);

  const visibleTasks = useMemo(() => {
    const normalized = query.trim().toLocaleLowerCase();
    return tasks.filter((task) => {
      const matchesStatus = filter === "all" || task.status === filter;
      const matchesQuery =
        !normalized
        || [task.title, task.description || "", agentMap.get(task.owner_agent_id || "") || "", roleMap.get(task.owner_role_id || "") || ""]
          .some((value) => value.toLocaleLowerCase().includes(normalized));
      return matchesStatus && matchesQuery;
    });
  }, [tasks, filter, query, agentMap, roleMap]);

  const selectedTask = tasks.find((task) => task.id === selectedId) || null;
  const selectedRun = selectedTask
    ? runs
        .filter((run) => run.task_id === selectedTask.id)
        .sort((a, b) => (Date.parse(b.created_at || "") || 0) - (Date.parse(a.created_at || "") || 0))[0] || null
    : null;

  useEffect(() => {
    if (!orgId || !selectedTask) {
      setTimeline([]);
      setTimelineHasMore(false);
      return;
    }
    const sequence = ++timelineSequence.current;
    let active = true;
    setTimeline([]);
    setTimelineHasMore(false);
    setTimelineLoadingMore(false);
    setTimelineLoading(true);
    setTimelineError("");
    apiJson<TimelinePage>(`/organizations/${orgId}/tasks/${selectedTask.id}/timeline?limit=50&offset=0`)
      .then((page) => {
        if (active && sequence === timelineSequence.current) {
          setTimeline(page.items);
          setTimelineHasMore(page.has_more);
        }
      })
      .catch((cause) => {
        if (active && sequence === timelineSequence.current) setTimelineError(errorMessage(cause, "加载任务证据时间线失败"));
      })
      .finally(() => {
        if (active && sequence === timelineSequence.current) setTimelineLoading(false);
      });
    return () => {
      active = false;
      timelineSequence.current += 1;
    };
  }, [orgId, selectedTask?.id, tasks, runs]);

  async function loadMoreTimeline() {
    if (!orgId || !selectedTask || timelineLoadingMore || !timelineHasMore) return;
    setTimelineLoadingMore(true);
    const sequence = timelineSequence.current;
    try {
      const page = await apiJson<TimelinePage>(`/organizations/${orgId}/tasks/${selectedTask.id}/timeline?limit=50&offset=${timeline.length}`);
      if (sequence !== timelineSequence.current) return;
      setTimeline((current) => [...current, ...page.items]);
      setTimelineHasMore(page.has_more);
    } catch (cause) {
      if (sequence === timelineSequence.current) setTimelineError(errorMessage(cause, "加载更多任务事件失败"));
    } finally {
      if (sequence === timelineSequence.current) setTimelineLoadingMore(false);
    }
  }

  const selectTask = (taskId: string) => {
    setSelectedId(taskId);
    patchQuery({ selected: taskId, taskId: null });
  };

  const counts = useMemo(
    () => Object.fromEntries(filters.map((key) => [key, key === "all" ? tasks.length : tasks.filter((task) => task.status === key).length])) as Record<Filter, number>,
    [tasks],
  );

  async function createTask(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setCreateError("");
    setError("");
    setNotice("");
    const requiredCapabilities = taskCaps
      .split("\n")
      .map((line) => line.trim())
      .filter(Boolean)
      .map((line) => {
        const [code, level] = line.split(":").map((part) => part.trim());
        return { code, min_proficiency: Number(level || 3) };
      });
    try {
      const created = await postJson<Task>(`/organizations/${orgId}/tasks`, {
        title: taskTitle.trim(),
        description: taskDescription.trim() || null,
        goal_id: taskGoalId || null,
        owner_role_id: taskRoleId || null,
        owner_agent_id: null,
        acceptance_criteria: taskAcceptance.split("\n").map((line) => line.trim()).filter(Boolean),
        risk_level: taskRisk,
        required_capabilities: requiredCapabilities,
        budget_limit: taskBudget ? Number(taskBudget) : null,
      });
      await refresh(orgId, created.id);
      patchQuery({ selected: created.id, taskId: null });
      setTaskTitle("");
      setTaskDescription("");
      setTaskGoalId("");
      setTaskRoleId("");
      setTaskRisk("low");
      setTaskCaps("");
      setTaskAcceptance("");
      setTaskBudget("");
      setShowCreateForm(false);
      setNotice("任务已创建，可在右侧直接生成候选分派");
    } catch (cause) {
      setCreateError(errorMessage(cause, "创建任务失败"));
    } finally {
      setBusy(false);
    }
  }

  async function transition(targetStatus: string) {
    if (!selectedTask) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await postJson(`/organizations/${orgId}/tasks/${selectedTask.id}/transitions`, {
        target_status: targetStatus,
        expected_status: selectedTask.status,
      });
      await refresh(orgId, selectedTask.id);
      setNotice(
        targetStatus === "done"
          ? "任务已验收完成"
          : targetStatus === "ready"
            ? "任务已放回待执行"
            : "任务状态已更新",
      );
    } catch (cause) {
      setError(errorMessage(cause, "任务状态更新失败"));
    } finally {
      setBusy(false);
    }
  }

  async function startExecution(task: Task) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const run = await postJson<Run>(`/organizations/${orgId}/tasks/${task.id}/execution-runs`, {
        idempotency_key: crypto.randomUUID(),
      });
      await refresh(orgId, task.id);
      setNotice(
        run.status === "awaiting_approval"
          ? "已创建执行记录，因风险策略要求正等待人工审批（可前往「执行」页审批）"
          : `已创建执行记录 ${run.id.slice(0, 8)}`,
      );
    } catch (cause) {
      setError(errorMessage(cause, "创建执行失败"));
    } finally {
      setBusy(false);
    }
  }

  const executionLink = selectedTask
    ? `/execution?${new URLSearchParams({
        orgId,
        taskId: selectedTask.id,
        ...(selectedRun ? { runId: selectedRun.id } : {}),
        returnTo: `/tasks?orgId=${encodeURIComponent(orgId)}&status=${filter}&q=${encodeURIComponent(query)}&selected=${encodeURIComponent(selectedTask.id)}`,
      }).toString()}`
    : "/execution";

  if (orgsLoading || (loading && !tasks.length)) return <main className="loading">正在加载任务工作台…</main>;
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
      activePath="/tasks"
      workspaceSwitcher={<OrganizationSwitcher organizations={organizations} value={orgId} onChange={setOrgId} ariaLabel="切换公司" />}
      headerActions={
        <button type="button" className="icon-button" title="刷新数据" aria-label="刷新数据" onClick={() => void refresh(orgId)}>
          <Icon name="refresh" size={15} />
        </button>
      }
    >
      <main className="content task-workspace">
        <PageHeader
          eyebrow="TASK LIFECYCLE"
          title="任务"
          detail="创建任务、生成可解释分派、启动执行并完成交付验收，全生命周期在同一页闭环。"
          actions={
            <button type="button" className="primary-button compact" onClick={() => { setCreateError(""); setShowCreateForm(true); }}>
              ＋ 新建任务
            </button>
          }
        />

        <Notices error={error || orgsError} notice={notice} onClearError={() => setError("")} onClearNotice={() => setNotice("")} />

        <div className="metric-grid task-lifecycle-metrics">
          <div className="metric-card"><span>全部任务</span><strong>{tasks.length}</strong><small>当前组织任务总量</small></div>
          <div className="metric-card"><span>待分派</span><strong>{counts.backlog}</strong><small>等待生成候选并分派</small></div>
          <div className="metric-card"><span>执行中</span><strong>{counts.running}</strong><small>正在运行的任务</small></div>
          <div className="metric-card"><span>待验收</span><strong>{counts.review}</strong><small>等待人工确认交付</small></div>
        </div>

        <div className="task-workspace-layout">
          <section className="panel-card task-inbox">
            <div className="panel-heading">
              <div><h2>任务列表</h2><p>{visibleTasks.length} / {tasks.length} 项</p></div>
              <button type="button" className="text-button" onClick={() => void refresh(orgId)}>刷新</button>
            </div>
            <label className="field">
              <span>搜索任务</span>
              <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="任务名称、描述、负责人或岗位" />
            </label>
            <div className="task-filter-list">
              {filters.map((key) => (
                <button type="button" key={key} className={filter === key ? "active" : ""} onClick={() => setFilter(key)}>
                  <span>{key === "all" ? "全部" : statusMeta[key]?.label || key}</span>
                  <b>{counts[key]}</b>
                </button>
              ))}
            </div>
            <div className="task-inbox-list">
              {visibleTasks.map((task) => (
                <button
                  type="button"
                  key={task.id}
                  className={selectedId === task.id ? "task-inbox-item selected" : "task-inbox-item"}
                  onClick={() => selectTask(task.id)}
                >
                  <span className={`status-dot ${task.status}`} />
                  <span className="task-inbox-copy">
                    <strong>{task.title}</strong>
                    <small>{agentMap.get(task.owner_agent_id || "") || roleMap.get(task.owner_role_id || "") || "尚未分配负责人"}</small>
                  </span>
                  <StatusBadge status={task.status} label={statusMeta[task.status]?.label || task.status} />
                </button>
              ))}
              {!visibleTasks.length && (
                <div className="empty-state">没有符合条件的任务。调整筛选条件，或点击右上角「＋ 新建任务」。</div>
              )}
            </div>
          </section>

          <section className="panel-card task-detail">
            {selectedTask ? (
              <>
                <div className="panel-heading task-detail-heading">
                  <div>
                    <div className="eyebrow">TASK DETAIL</div>
                    <h2>{selectedTask.title}</h2>
                    <p>{selectedTask.id}{selectedTask.goal_id && goalMap.get(selectedTask.goal_id) ? ` · 目标：${goalMap.get(selectedTask.goal_id)}` : ""}</p>
                  </div>
                  <StatusBadge status={selectedTask.status} label={statusMeta[selectedTask.status]?.label || selectedTask.status} dot={selectedTask.status === "running"} />
                </div>

                <p className="task-detail-description">{selectedTask.description || "暂无任务说明"}</p>

                <div className="task-facts">
                  <div><small>负责人 Agent</small><strong>{agentMap.get(selectedTask.owner_agent_id || "") || "尚未分配"}</strong></div>
                  <div><small>责任岗位</small><strong>{roleMap.get(selectedTask.owner_role_id || "") || "未限定岗位"}</strong></div>
                  <div><small>风险等级</small><strong>{riskLabels[selectedTask.risk_level] || selectedTask.risk_level}</strong></div>
                  <div><small>最近运行</small><strong>{selectedRun ? runStatusLabel[selectedRun.status] || selectedRun.status : "尚无运行记录"}</strong></div>
                </div>

                <section className="task-detail-section">
                  <h3>能力要求</h3>
                  <div className="task-requirement-list">
                    {(selectedTask.required_capabilities || []).length
                      ? selectedTask.required_capabilities.map((item) => <span key={item.code}>{item.code} · ≥{item.min_proficiency}/5</span>)
                      : <span className="muted">未指定任务级能力要求</span>}
                  </div>
                </section>

                <section className="task-detail-section">
                  <h3>验收标准</h3>
                  {(selectedTask.acceptance_criteria || []).length
                    ? <ul>{selectedTask.acceptance_criteria.map((criterion, index) => <li key={index}>{criterion}</li>)}</ul>
                    : <p className="muted">尚未定义验收标准</p>}
                </section>

                <div className="task-next-step">
                  <strong>下一步操作</strong>
                  <p>{statusMeta[selectedTask.status]?.hint || "请查看任务状态并选择下一步操作。"}</p>

                  {!selectedTask.owner_agent_id && ["backlog", "ready"].includes(selectedTask.status) ? (
                    <DispatchPanel
                      organizationId={orgId}
                      taskId={selectedTask.id}
                      agentNameById={agentMap}
                      onDispatched={async (msg) => {
                        await refresh(orgId, selectedTask.id);
                        setNotice(msg);
                      }}
                    />
                  ) : (
                    <div className="task-next-actions">
                      {selectedTask.status === "ready" && selectedTask.owner_agent_id && (
                        <>
                          <button
                            type="button"
                            className="primary-button"
                            disabled={busy || Boolean(policy?.paused)}
                            onClick={() => void startExecution(selectedTask)}
                          >
                            {busy ? "创建中…" : "创建执行"}
                          </button>
                          {policy?.paused && <small className="muted">组织执行已暂停：{policy.pause_reason || "请先在「执行」页恢复"}</small>}
                        </>
                      )}
                      {selectedTask.status === "running" && (
                        <Link className="primary-button" href={executionLink}>在执行页查看运行 →</Link>
                      )}
                      {selectedTask.status === "failed" && (
                        <>
                          <Link className="primary-button" href={executionLink}>查看失败原因与重试 →</Link>
                          <button type="button" className="secondary-button" disabled={busy} onClick={() => void transition("ready")}>放回待执行</button>
                        </>
                      )}
                      {selectedTask.status === "review" && (
                        <>
                          <button type="button" className="primary-button" disabled={busy} onClick={() => void transition("done")}>验收通过</button>
                          <button type="button" className="secondary-button" disabled={busy} onClick={() => void transition("ready")}>退回待执行</button>
                          {selectedRun && <Link className="text-button" href={executionLink}>查看交付物与日志 →</Link>}
                        </>
                      )}
                      {selectedTask.status === "blocked" && (
                        <button type="button" className="primary-button" disabled={busy} onClick={() => void transition("ready")}>解除阻塞并重新排队</button>
                      )}
                      {selectedTask.status === "done" && (
                        <>
                          <StatusBadge status="done" label="已完成交付" />
                          {selectedRun && <Link className="text-button" href={executionLink}>查看历史运行 →</Link>}
                        </>
                      )}
                      {selectedTask.status === "cancelled" && <span className="muted">任务已取消，不提供状态变更。</span>}
                    </div>
                  )}
                </div>

                {selectedRun && (
                  <div className="task-run-reference">
                    <span>最近执行记录</span>
                    <strong>{selectedRun.id}</strong>
                    <small>
                      {runStatusLabel[selectedRun.status] || selectedRun.status}
                      {" · "}成本 {formatCost(selectedRun.total_cost_micros)}
                      {" · "}尝试 {selectedRun.attempt_count ?? "未知"}
                      {" · "}{selectedRun.created_at ? new Date(selectedRun.created_at).toLocaleString() : "时间不可用"}
                    </small>
                    <Link className="text-button" href={executionLink}>检视运行详情 →</Link>
                  </div>
                )}

                <section className="task-detail-section task-timeline">
                  <div className="timeline-heading">
                    <h3>生命周期与证据</h3>
                    <span>{timeline.length} 条已加载</span>
                  </div>
                  <div className="timeline-filters">
                    {timelineTypes.map((type) => (
                      <button
                        type="button"
                        key={type}
                        className={timelineFilter === type ? "active" : ""}
                        onClick={() => setTimelineFilter(type)}
                      >
                        {type === "all" ? "全部" : timelineLabels[type]}
                      </button>
                    ))}
                  </div>
                  {timelineLoading ? (
                    <p className="muted">正在加载任务事件…</p>
                  ) : timelineError && !timeline.length ? (
                    <p className="timeline-error">{timelineError}</p>
                  ) : timeline.length ? (
                    <>
                      <ol>
                        {timeline
                          .filter((item) => timelineFilter === "all" || item.type === timelineFilter)
                          .map((item) => (
                            <li key={`${item.type}:${item.id}`}>
                              <span className={`timeline-marker ${item.type}`} />
                              <div className="timeline-copy">
                                <strong>{timelineEventLabels[item.event] || item.event}</strong>
                                <small>{new Date(item.occurred_at).toLocaleString()} · {item.actor_type || "system"}{item.actor_id ? ` / ${item.actor_id}` : ""}</small>
                                {(item.from_status || item.to_status) && <small>{item.from_status || "初始"} → {item.to_status || "未知"}</small>}
                                {item.title && <small>交付物：{item.title}</small>}
                                {item.tool_code && <small>工具：{item.tool_code}</small>}
                                {item.error_code && <small>错误代码：{item.error_code}</small>}
                                {item.attempt !== undefined && <small>执行尝试：{item.attempt}</small>}
                                {item.episode !== undefined && <small>恢复轮次：{item.episode}</small>}
                                {item.evidence_hash && <code title={item.evidence_hash}>SHA-256 · {item.evidence_hash.slice(0, 16)}…</code>}
                                {item.reference_id && <small>关联记录：{item.reference_id}</small>}
                              </div>
                              <span className="timeline-type">{timelineLabels[item.type] || item.type}</span>
                            </li>
                          ))}
                      </ol>
                      {timelineHasMore && (
                        <button type="button" className="secondary-button timeline-more" disabled={timelineLoadingMore} onClick={() => void loadMoreTimeline()}>
                          {timelineLoadingMore ? "正在加载…" : "加载更多事件"}
                        </button>
                      )}
                      {timelineError && <p className="timeline-error">{timelineError}</p>}
                    </>
                  ) : (
                    <p className="muted">暂无生命周期事件。任务创建、分派、运行与交付记录会在这里汇总。</p>
                  )}
                </section>
              </>
            ) : (
              <div className="empty-state">选择一项任务，查看负责人、生成分派、创建执行和验收交付物。</div>
            )}
          </section>
        </div>

        <footer className="footer-note">任务状态与执行记录来自服务端；分派、运行审批、工具授权和执行治理仍由各自的服务端策略控制。</footer>
      </main>
      <SideDrawer
        open={showCreateForm}
        onClose={() => setShowCreateForm(false)}
        size="sm"
        eyebrow="NEW TASK"
        title="新建任务"
        subtitle="任务创建后保持待分派状态，在任务详情中通过候选评分与人工确认分派 Agent。"
        busy={busy}
        footer={
          <>
            <button type="button" className="secondary-button" disabled={busy} onClick={() => setShowCreateForm(false)}>取消</button>
            <button type="submit" form="create-task-drawer-form" className="primary-button" disabled={busy}>
              {busy ? "创建中…" : "创建任务"}
            </button>
          </>
        }
      >
        <Notices error={createError} onClearError={() => setCreateError("")} />
        <form id="create-task-drawer-form" className="drawer-form-grid" onSubmit={createTask}>
          <Field label="任务名称"><input autoFocus required value={taskTitle} onChange={(e) => setTaskTitle(e.target.value)} placeholder="例如：分析目标市场并形成研究报告" /></Field>
          <Field label="关联经营目标（可选）">
            <select value={taskGoalId} onChange={(e) => setTaskGoalId(e.target.value)}>
              <option value="">不关联目标</option>
              {goals.map((g) => <option key={g.id} value={g.id}>{g.title}</option>)}
            </select>
          </Field>
          <Field label="责任岗位（可选）">
            <select value={taskRoleId} onChange={(e) => setTaskRoleId(e.target.value)}>
              <option value="">由调度策略匹配</option>
              {roles.map((r) => <option key={r.id} value={r.id}>{r.name} · 风险上限 {riskLabels[r.risk_ceiling] || r.risk_ceiling}</option>)}
            </select>
          </Field>
          <Field label="风险等级">
            <select value={taskRisk} onChange={(e) => setTaskRisk(e.target.value)}>
              {Object.entries(riskLabels).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </Field>
          <Field label="任务说明"><textarea rows={2} value={taskDescription} onChange={(e) => setTaskDescription(e.target.value)} placeholder="任务背景、边界和预期交付" /></Field>
          <Field label="所需能力（可选，每行 code:min_level）"><textarea rows={2} value={taskCaps} onChange={(e) => setTaskCaps(e.target.value)} placeholder={"research.synthesis:3\ndata.analysis:4"} /></Field>
          <Field label="验收标准（每行一项）"><textarea required rows={3} value={taskAcceptance} onChange={(e) => setTaskAcceptance(e.target.value)} placeholder={"交付研究报告\n结论附有可核验来源"} /></Field>
          <Field label="预算上限（预留，当前不执行计量）"><input type="number" min="0" value={taskBudget} onChange={(e) => setTaskBudget(e.target.value)} placeholder="例如 1000" /></Field>
        </form>
      </SideDrawer>
    </WorkbenchShell>
  );
}
