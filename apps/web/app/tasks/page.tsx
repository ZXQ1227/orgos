"use client";

import Link from "next/link";
import { FormEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { DispatchPanel } from "../../components/dispatch-panel";
import { Icon } from "../../components/icon";
import { OrganizationSwitcher } from "../../components/organization-switcher";
import { Field, Notices, PageHeader } from "../../components/page-parts";
import { useReasonDialog } from "../../components/reason-dialog";
import { SideDrawer } from "../../components/side-drawer";
import { StatusBadge } from "../../components/status-badge";
import { TaskAcceptancePanel } from "../../components/task-acceptance-panel";
import { WorkbenchShell } from "../../components/workbench-shell";
import { apiJson, errorMessage, postJson } from "../../lib/api";
import { patchQuery, readQueryParam, useOrganizations } from "../../lib/use-organizations";

type Goal = { id: string; title: string };
type Role = { id: string; name: string; risk_ceiling: string };
type Agent = { id: string; display_name: string };
type Requirement = { code: string; min_proficiency: number };
type DraftSkill = {
  kind?: string;
  executable?: boolean;
  revision?: number;
  code?: string;
  display_name?: string;
  purpose?: string;
  feedback_incorporated?: string | null;
  updated_at?: string | null;
};
type Task = {
  id: string;
  title: string;
  description?: string | null;
  status: string;
  attention_reason?: string | null;
  auto_provisioned_agent?: boolean;
  draft_skill_json?: DraftSkill | null;
  last_review_feedback?: string | null;
  goal_id?: string | null;
  owner_role_id?: string | null;
  owner_agent_id?: string | null;
  acceptance_criteria: string[];
  risk_level: string;
  required_capabilities: Requirement[];
};
type Run = {
  id: string;
  task_id: string;
  agent_id: string;
  status: string;
  created_at?: string | null;
  attempt_count?: number;
  error_code?: string | null;
  error_message?: string | null;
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
  "task.accepted": "任务验收通过",
  "task.review_rejected": "验收退回并优化重跑",
  "task.auto_provisioned": "自动装配执行 Agent 与技能草案",
  "task.auto_provision_blocked_high_risk": "高风险任务拦截自动装配",
  "dispatch.auto_assigned": "自动分派 Agent",
  "deliverable.created": "提交交付物",
};

const statusMeta: Record<string, { label: string; hint: string }> = {
  running: {
    label: "执行中",
    hint: "任务已自动分派（或装配最小权限 Agent）并进入受控执行；可前往执行页查看实时事件，或按需改派 Agent。",
  },
  needs_attention: {
    label: "待介入",
    hint: "任务需要人工处理（高风险审批、执行失败、缺少可用 Agent 或组织执行暂停），处理后会自动恢复执行。",
  },
  review: {
    label: "待验收",
    hint: "交付物已生成，后台已自动提取可复用经验。请核对验收标准并决定固化能力或退回优化重跑。",
  },
  done: {
    label: "已完成",
    hint: "任务已通过验收，相关经验与 Agent 能力已完成校准，可在「能力进化」页继续评估与发布技能。",
  },
  cancelled: {
    label: "已取消",
    hint: "任务已取消，保留历史执行与审计记录。",
  },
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

const riskLabels: Record<string, string> = {
  low: "低风险",
  medium: "中风险",
  high: "高风险",
  critical: "关键风险",
};

function describeAttentionReason(reason?: string | null): string {
  if (!reason) return "该任务当前处于待介入状态，请检查负责人、执行审批或运行日志。";
  if (reason === "high_risk_no_eligible_agent") {
    return "高/关键风险任务无匹配的高权限 Agent（安全边界禁止自动装配）；请手动分派合规 Agent 或调整岗位风险上限。";
  }
  if (reason === "awaiting_execution_approval") {
    return "高风险任务运行正等待人工审批，批准后将立即进入执行队列。";
  }
  if (reason === "execution_rejected") {
    return "最近一次执行审批被拒绝；修改方案或改派后可重新启动执行。";
  }
  if (reason === "role_risk_ceiling_insufficient") {
    return "指定岗位的风险上限低于当前任务风险等级，请改派更高权限的岗位或 Agent。";
  }
  if (reason === "org_paused_or_concurrency_limit") {
    return "组织运行已暂停或达到并发上限，恢复运行或空闲后可立即启动执行。";
  }
  if (reason === "legacy_unstarted") {
    return "历史未启动任务已自动归入待介入，可直接分派或启动执行。";
  }
  if (reason.startsWith("execution_failed:")) {
    return `最近一次执行失败（错误代码：${reason.slice("execution_failed:".length)}），请查看原因后重试或改派 Agent。`;
  }
  if (reason.startsWith("auto_start_deferred:")) {
    return `自动启动被策略暂缓（${reason.slice("auto_start_deferred:".length)}），处理后可手动触发执行。`;
  }
  return `待介入原因：${reason}`;
}

const filters = ["all", "running", "needs_attention", "review", "done"] as const;
type Filter = (typeof filters)[number];

export default function TaskWorkspace() {
  const { organizations, orgId, setOrgId, loading: orgsLoading, error: orgsError } = useOrganizations();
  const { open: openReason, dialog: reasonDialog } = useReasonDialog();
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
  const [showReassignDrawer, setShowReassignDrawer] = useState(false);
  const [createError, setCreateError] = useState("");

  const [taskTitle, setTaskTitle] = useState("");
  const [taskDescription, setTaskDescription] = useState("");
  const [taskGoalId, setTaskGoalId] = useState("");
  const [taskRoleId, setTaskRoleId] = useState("");
  const [taskRisk, setTaskRisk] = useState("low");
  const [taskCaps, setTaskCaps] = useState("");
  const [taskAcceptance, setTaskAcceptance] = useState("");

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
    setShowReassignDrawer(false);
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
    setShowReassignDrawer(false);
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
      setShowCreateForm(false);
      if (created.status === "needs_attention") {
        setNotice(`任务已创建，因「${describeAttentionReason(created.attention_reason)}」进入待介入。`);
      } else if (created.auto_provisioned_agent) {
        setNotice("任务已创建：无匹配 Agent，系统已自动装配最小权限新 Agent 与技能草案并启动执行。");
      } else {
        setNotice("任务已创建并自动分派给最匹配 Agent 启动执行。");
      }
    } catch (cause) {
      setCreateError(errorMessage(cause, "创建任务失败"));
    } finally {
      setBusy(false);
    }
  }

  async function cancelTask(task: Task) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await postJson(`/organizations/${orgId}/tasks/${task.id}/transitions`, {
        target_status: "cancelled",
        expected_status: task.status,
      });
      await refresh(orgId, task.id);
      setNotice("任务已取消");
    } catch (cause) {
      setError(errorMessage(cause, "取消任务失败"));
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
          ? "已创建执行记录，因高风险策略正等待人工审批"
          : `已启动新执行 ${run.id.slice(0, 8)}`,
      );
    } catch (cause) {
      setError(errorMessage(cause, "启动执行失败"));
    } finally {
      setBusy(false);
    }
  }

  function approveSelectedRun(run: Run) {
    openReason({
      title: "批准高风险任务执行",
      description: `批准执行记录 ${run.id.slice(0, 8)} 后，任务将自动恢复为执行中并由受控执行器运行。`,
      confirmLabel: "批准并开始执行",
      reasonPlaceholder: "例如：已核对风险边界与验收标准，允许执行",
      onConfirm: async ({ reason }) => {
        await postJson(`/organizations/${orgId}/tasks/${run.task_id}/execution-runs/${run.id}/approval`, {
          approved: true,
          reason,
        });
        await refresh(orgId, selectedTask?.id);
        setNotice(`已批准执行 ${run.id.slice(0, 8)}，任务已恢复执行中`);
      },
    });
  }

  function retrySelectedRun(run: Run) {
    openReason({
      title: "重试失败的执行",
      description: `为失败的执行记录 ${run.id.slice(0, 8)} 触发新一轮受控重试。`,
      confirmLabel: "立即重试",
      reasonPlaceholder: "例如：外部模型超时已恢复，重新执行",
      onConfirm: async ({ reason }) => {
        await postJson(`/organizations/${orgId}/execution-runs/${run.id}/retry`, { reason });
        await refresh(orgId, selectedTask?.id);
        setNotice(`已重新排队执行 ${run.id.slice(0, 8)}`);
      },
    });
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
          eyebrow="TASK AUTOLOOP"
          title="任务"
          detail="创建任务后自动分派或装配最小权限 Agent 立即执行；执行中自动沉淀经验，验收中固化并优化组织能力。"
          actions={
            <button type="button" className="primary-button compact" onClick={() => { setCreateError(""); setShowCreateForm(true); }}>
              ＋ 新建任务
            </button>
          }
        />

        <Notices error={error || orgsError} notice={notice} onClearError={() => setError("")} onClearNotice={() => setNotice("")} />

        <div className="metric-grid task-lifecycle-metrics">
          <div className="metric-card"><span>全部任务</span><strong>{tasks.length}</strong><small>当前组织任务总量</small></div>
          <div className="metric-card"><span>执行中</span><strong>{counts.running}</strong><small>自动分派并运行中的任务</small></div>
          <div className="metric-card"><span>待介入</span><strong>{counts.needs_attention}</strong><small>需审批、失败重试或补配 Agent</small></div>
          <div className="metric-card"><span>待验收</span><strong>{counts.review}</strong><small>等待验收并固化沉淀的能力</small></div>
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
                    <small>
                      {agentMap.get(task.owner_agent_id || "") || roleMap.get(task.owner_role_id || "") || "待分配负责人"}
                      {task.auto_provisioned_agent ? " · 自动装配" : ""}
                    </small>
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
                  <div>
                    <small>负责 Agent</small>
                    <strong>
                      {agentMap.get(selectedTask.owner_agent_id || "") || "尚未分配"}
                      {selectedTask.auto_provisioned_agent ? "（自动装配）" : ""}
                    </strong>
                  </div>
                  <div><small>责任岗位</small><strong>{roleMap.get(selectedTask.owner_role_id || "") || "通用自动匹配"}</strong></div>
                  <div><small>风险等级</small><strong>{riskLabels[selectedTask.risk_level] || selectedTask.risk_level}</strong></div>
                  <div><small>最近运行</small><strong>{selectedRun ? runStatusLabel[selectedRun.status] || selectedRun.status : "等待创建"}</strong></div>
                </div>

                {selectedTask.draft_skill_json && (
                  <div className="task-draft-skill-card">
                    <div className="task-draft-skill-head">
                      <strong>
                        执行技能草案 · {selectedTask.draft_skill_json.code || "task.draft"}
                      </strong>
                      <StatusBadge
                        status="draft"
                        label={`v${selectedTask.draft_skill_json.revision || 1} · 声明式参考`}
                      />
                    </div>
                    <small>{selectedTask.draft_skill_json.purpose || selectedTask.title}</small>
                    {selectedTask.last_review_feedback && (
                      <small>最近退回优化反馈：{selectedTask.last_review_feedback}</small>
                    )}
                  </div>
                )}

                <section className="task-detail-section">
                  <h3>能力要求</h3>
                  <div className="task-requirement-list">
                    {(selectedTask.required_capabilities || []).length
                      ? selectedTask.required_capabilities.map((item) => <span key={item.code}>{item.code} · ≥{item.min_proficiency}/5</span>)
                      : <span className="muted">未指定任务级能力要求（按通用执行能力匹配）</span>}
                  </div>
                </section>

                <section className="task-detail-section">
                  <h3>验收标准</h3>
                  {(selectedTask.acceptance_criteria || []).length
                    ? <ul>{selectedTask.acceptance_criteria.map((criterion, index) => <li key={index}>{criterion}</li>)}</ul>
                    : <p className="muted">尚未定义验收标准</p>}
                </section>

                <div className="task-next-step">
                  <strong>当前阶段与操作</strong>
                  <p>{statusMeta[selectedTask.status]?.hint || "请查看任务状态并选择下一步操作。"}</p>

                  {selectedTask.status === "needs_attention" && (
                    <div className="task-attention-banner">
                      {describeAttentionReason(selectedTask.attention_reason)}
                    </div>
                  )}

                  {selectedTask.status === "review" ? (
                    <>
                      <TaskAcceptancePanel
                        organizationId={orgId}
                        taskId={selectedTask.id}
                        onCompleted={async (msg) => {
                          await refresh(orgId, selectedTask.id);
                          setNotice(msg);
                        }}
                      />
                      <div className="task-next-actions" style={{ marginTop: 8 }}>
                        <button type="button" className="text-button" onClick={() => setShowReassignDrawer(true)}>
                          改派 Agent
                        </button>
                        {selectedRun && <Link className="text-button" href={executionLink}>查看完整运行与工具日志 →</Link>}
                      </div>
                    </>
                  ) : (
                    <div className="task-next-actions">
                      {selectedTask.status === "running" && (
                        <>
                          <Link className="primary-button" href={executionLink}>在执行页查看实时运行 →</Link>
                          <button type="button" className="secondary-button" disabled={busy} onClick={() => setShowReassignDrawer(true)}>
                            改派 Agent
                          </button>
                          <button type="button" className="text-button" disabled={busy} onClick={() => void cancelTask(selectedTask)}>
                            取消任务
                          </button>
                        </>
                      )}

                      {selectedTask.status === "needs_attention" && (
                        <>
                          {selectedRun?.status === "awaiting_approval" && (
                            <button type="button" className="primary-button" disabled={busy} onClick={() => approveSelectedRun(selectedRun)}>
                              批准并开始执行
                            </button>
                          )}
                          {selectedRun?.status === "failed" && (
                            <button type="button" className="primary-button" disabled={busy} onClick={() => retrySelectedRun(selectedRun)}>
                              重试执行
                            </button>
                          )}
                          {selectedTask.owner_agent_id && selectedRun?.status !== "awaiting_approval" && selectedRun?.status !== "failed" && (
                            <button
                              type="button"
                              className="primary-button"
                              disabled={busy || Boolean(policy?.paused)}
                              onClick={() => void startExecution(selectedTask)}
                            >
                              {busy ? "启动中…" : "立即启动执行"}
                            </button>
                          )}
                          <button type="button" className="secondary-button" disabled={busy} onClick={() => setShowReassignDrawer(true)}>
                            {selectedTask.owner_agent_id ? "改派 Agent" : "手动分派 Agent"}
                          </button>
                          <Link className="text-button" href={executionLink}>查看执行详情 →</Link>
                          <button type="button" className="text-button" disabled={busy} onClick={() => void cancelTask(selectedTask)}>
                            取消任务
                          </button>
                          {policy?.paused && <small className="muted">组织执行已暂停：{policy.pause_reason || "请先在「执行」页恢复"}</small>}
                        </>
                      )}

                      {selectedTask.status === "done" && (
                        <>
                          <StatusBadge status="done" label="已完成交付并校准能力" />
                          <Link className="secondary-button" href={`/capabilities?orgId=${encodeURIComponent(orgId)}`}>
                            前往能力进化页评估/发布 →
                          </Link>
                          {selectedRun && <Link className="text-button" href={executionLink}>查看历史运行 →</Link>}
                        </>
                      )}

                      {selectedTask.status === "cancelled" && (
                        <span className="muted">任务已取消，保留历史执行与审计记录。</span>
                      )}
                    </div>
                  )}
                </div>

                {selectedRun && (
                  <div className="task-run-reference">
                    <span>最近执行记录</span>
                    <strong>{selectedRun.id}</strong>
                    <small>
                      {runStatusLabel[selectedRun.status] || selectedRun.status}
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
                    <p className="muted">暂无生命周期事件。任务自动分派、执行、经验沉淀与验收记录会在这里汇总。</p>
                  )}
                </section>
              </>
            ) : (
              <div className="empty-state">选择一项任务，查看自动分派与执行状态、验收交付物并固化组织能力。</div>
            )}
          </section>
        </div>

        <footer className="footer-note">任务创建后自动分派与启动，但高风险审批、工具授权与 Skill 发布仍由服务端治理策略严格把关。</footer>
      </main>

      <SideDrawer
        open={showCreateForm}
        onClose={() => setShowCreateForm(false)}
        size="sm"
        eyebrow="NEW TASK"
        title="新建任务"
        subtitle="任务创建后将自动匹配最合适 Agent 或装配最小权限新 Agent 与技能草案并立即启动执行（高风险任务将进入待介入等待审批）。"
        busy={busy}
        footer={
          <>
            <button type="button" className="secondary-button" disabled={busy} onClick={() => setShowCreateForm(false)}>取消</button>
            <button type="submit" form="create-task-drawer-form" className="primary-button" disabled={busy}>
              {busy ? "创建并启动中…" : "创建并自动执行"}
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
              <option value="">由系统自动匹配或装配</option>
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
        </form>
      </SideDrawer>

      <SideDrawer
        open={showReassignDrawer && Boolean(selectedTask)}
        onClose={() => setShowReassignDrawer(false)}
        size="md"
        eyebrow="REASSIGN AGENT"
        title="手动分派 / 改派 Agent"
        subtitle="按候选能力评分、剩余并发与岗位风险上限人工指定执行 Agent；确认后任务将归属所选 Agent。"
      >
        {selectedTask && (
          <DispatchPanel
            organizationId={orgId}
            taskId={selectedTask.id}
            agentNameById={agentMap}
            onDispatched={async (msg) => {
              await refresh(orgId, selectedTask.id);
              setShowReassignDrawer(false);
              setNotice(msg);
            }}
          />
        )}
      </SideDrawer>

      {reasonDialog}
    </WorkbenchShell>
  );
}
