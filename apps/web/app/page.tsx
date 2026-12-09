"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { FormEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Icon } from "../components/icon";
import { OrganizationSwitcher } from "../components/organization-switcher";
import { Field, Notices } from "../components/page-parts";
import { SideDrawer } from "../components/side-drawer";
import { StatusBadge } from "../components/status-badge";
import { TaskAcceptancePanel } from "../components/task-acceptance-panel";
import { WorkbenchShell } from "../components/workbench-shell";
import { apiJson, errorMessage, postJson } from "../lib/api";
import { useAdaptivePolling } from "../lib/use-adaptive-polling";
import { readQueryParam, useOrganizations } from "../lib/use-organizations";

type Role = { id: string; name: string; code: string };
type Agent = { id: string; display_name: string; role_id: string; status: string };
type Goal = {
  id: string;
  title: string;
  description: string;
  status: string;
  due_at?: string | null;
  final_summary_markdown?: string | null;
  completed_at?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
};
type PlanTask = {
  title: string;
  description: string;
  owner_role_code?: string | null;
  risk_level?: string;
  acceptance_criteria?: string[];
  depends_on?: number[];
};
type Plan = {
  id: string;
  goal_id: string;
  status: string;
  provider: string;
  model: string;
  title: string;
  goal_interpretation: string;
  summary: string;
  assumptions: string[];
  risks: string[];
  tasks: PlanTask[];
  content_hash: string;
  applied_task_ids: string[];
};
type AutoQaReport = {
  passed: boolean;
  score: number;
  judge_mode: string;
  summary: string;
  unmet_criteria?: string[];
  revision_guidance?: string;
  attempt?: number;
};
type Task = {
  id: string;
  goal_id?: string | null;
  title: string;
  description?: string | null;
  status: string;
  attention_reason?: string | null;
  auto_provisioned_agent?: boolean;
  requires_human_review?: boolean;
  auto_qa_attempts?: number;
  auto_qa_report_json?: AutoQaReport | null;
  owner_role_id?: string | null;
  owner_agent_id?: string | null;
  acceptance_criteria: string[];
  risk_level: string;
};
type LatestRun = {
  id: string;
  task_id: string;
  agent_id: string;
  status: string;
  risk_level: string;
  attempt_count: number;
  max_attempts: number;
  error_code?: string | null;
  error_message?: string | null;
};
type LatestDeliverable = {
  id: string;
  run_id: string;
  kind: string;
  title: string;
  content: string;
  content_hash: string;
  created_at?: string | null;
};
type WorkspacePayload = {
  goals: Goal[];
  plans: Plan[];
  tasks: Task[];
  dependencies_by_task: Record<string, string[]>;
  latest_runs_by_task: Record<string, LatestRun>;
  latest_deliverables_by_task: Record<string, LatestDeliverable>;
  roles: Role[];
  agents: Agent[];
};
type InboxMeta = { summary: { total: number } };

const emptyWorkspace: WorkspacePayload = {
  goals: [],
  plans: [],
  tasks: [],
  dependencies_by_task: {},
  latest_runs_by_task: {},
  latest_deliverables_by_task: {},
  roles: [],
  agents: [],
};

const goalStatusLabel: Record<string, string> = {
  draft: "待规划",
  planning: "规划中",
  pending_approval: "待你确认开跑",
  in_progress: "自动推进中",
  completed: "已交付",
};

const taskStatusLabel: Record<string, string> = {
  running: "执行中",
  needs_attention: "待你介入",
  review: "质检 / 待验收",
  done: "已完成",
  cancelled: "已取消",
};

const riskLabel: Record<string, string> = {
  low: "低风险",
  medium: "中风险",
  high: "高风险",
  critical: "关键风险",
};

const goalSortWeight: Record<string, number> = {
  pending_approval: 0,
  in_progress: 1,
  planning: 2,
  draft: 3,
  completed: 4,
};

export default function CommandCenterHome() {
  const router = useRouter();
  const {
    organizations,
    orgId,
    setOrgId,
    loading: orgsLoading,
    error: orgsError,
    reload: reloadOrgs,
  } = useOrganizations();
  const loadSeq = useRef(0);

  const [workspace, setWorkspace] = useState<WorkspacePayload>(emptyWorkspace);
  const [inboxCount, setInboxCount] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  // Zero-friction Onboarding
  const [orgName, setOrgName] = useState("");
  const [orgDescription, setOrgDescription] = useState("");

  // Goal Composer
  const [goalInput, setGoalInput] = useState("");
  const [showMoreOptions, setShowMoreOptions] = useState(false);
  const [goalContext, setGoalContext] = useState("");
  const [goalDueAt, setGoalDueAt] = useState("");
  const [quickTaskMode, setQuickTaskMode] = useState(false);

  // Inline plan regeneration & goal feedback
  const [regenPlanId, setRegenPlanId] = useState("");
  const [regenFeedback, setRegenFeedback] = useState("");
  const [feedbackByGoal, setFeedbackByGoal] = useState<Record<string, string>>({});

  // Task detail SideDrawer
  const [selectedTaskId, setSelectedTaskId] = useState("");

  // Preserve legacy `/?tab=...` deep links cleanly
  useEffect(() => {
    const requestedTab = readQueryParam("tab");
    const requestedOrg = readQueryParam("orgId");
    const qs = requestedOrg ? `?orgId=${encodeURIComponent(requestedOrg)}` : "";
    if (requestedTab === "organization" || requestedTab === "agents") {
      router.replace(`/team${qs}`);
    }
  }, [router]);

  const refreshWorkspace = useCallback(async (id: string, silent = false) => {
    if (!id) {
      setWorkspace(emptyWorkspace);
      setInboxCount(null);
      return;
    }
    const seq = ++loadSeq.current;
    if (!silent) setError("");
    const [ws, inbox] = await Promise.all([
      apiJson<WorkspacePayload>(`/organizations/${id}/goals/workspace`),
      apiJson<InboxMeta>(`/organizations/${id}/operations/inbox?limit=1&offset=0`).catch(() => null),
    ]);
    if (seq !== loadSeq.current) return;
    setWorkspace(ws);
    setInboxCount(inbox ? inbox.summary.total : null);
  }, []);

  useEffect(() => {
    setWorkspace(emptyWorkspace);
    setInboxCount(null);
    setSelectedTaskId("");
    setRegenPlanId("");
    setRegenFeedback("");
    setFeedbackByGoal({});
    setError("");
    setNotice("");
    if (!orgId) {
      setLoading(false);
      return;
    }
    setLoading(true);
    let active = true;
    refreshWorkspace(orgId)
      .catch((cause) => {
        if (active) setError(errorMessage(cause, "指挥台数据加载失败"));
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [orgId, refreshWorkspace]);

  const hasActiveWork = useMemo(
    () =>
      workspace.goals.some((g) => g.status === "in_progress" || g.status === "planning")
      || workspace.tasks.some((t) => t.status === "running" || (t.status === "review" && !t.requires_human_review)),
    [workspace.goals, workspace.tasks],
  );

  useAdaptivePolling(
    async () => {
      if (!orgId) return;
      await refreshWorkspace(orgId, true);
    },
    { enabled: Boolean(orgId), isActive: hasActiveWork, fastMs: 2500, idleMs: 15000 },
  );

  const selectedOrg = organizations.find((item) => item.id === orgId);
  const roleById = useMemo(() => new Map(workspace.roles.map((r) => [r.id, r])), [workspace.roles]);
  const roleByCode = useMemo(() => new Map(workspace.roles.map((r) => [r.code, r])), [workspace.roles]);
  const agentById = useMemo(() => new Map(workspace.agents.map((a) => [a.id, a])), [workspace.agents]);

  const sortedGoals = useMemo(
    () =>
      [...workspace.goals].sort((a, b) => {
        const wa = goalSortWeight[a.status] ?? 5;
        const wb = goalSortWeight[b.status] ?? 5;
        if (wa !== wb) return wa - wb;
        return (Date.parse(b.updated_at || "") || 0) - (Date.parse(a.updated_at || "") || 0);
      }),
    [workspace.goals],
  );

  const standaloneTasks = useMemo(
    () => workspace.tasks.filter((t) => !t.goal_id),
    [workspace.tasks],
  );

  const selectedTask = workspace.tasks.find((t) => t.id === selectedTaskId) || null;
  const selectedTaskRun = selectedTask ? workspace.latest_runs_by_task[selectedTask.id] || null : null;
  const selectedTaskDeliverable = selectedTask
    ? workspace.latest_deliverables_by_task[selectedTask.id] || null
    : null;

  async function createOrganization(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!orgName.trim()) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const created = await postJson<{ id: string }>("/organizations", {
        name: orgName.trim(),
        description: orgDescription.trim() || null,
      });
      await reloadOrgs(created.id);
      setOrgName("");
      setOrgDescription("");
      setNotice("公司已建立，直接输入你的第一个目标即可开始自动运作");
    } catch (cause) {
      setError(errorMessage(cause, "创建公司失败"));
    } finally {
      setBusy(false);
    }
  }

  async function handleLaunch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const title = goalInput.trim();
    if (!title || !orgId) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      if (quickTaskMode) {
        const created = await postJson<Task>(`/organizations/${orgId}/tasks`, {
          title,
          description: goalContext.trim() || null,
          risk_level: "low",
        });
        setGoalInput("");
        setGoalContext("");
        setShowMoreOptions(false);
        await refreshWorkspace(orgId);
        setSelectedTaskId(created.id);
        setNotice("单任务已直接启动，系统已自动装配 Agent 并开始执行");
      } else {
        const res = await postJson<{ goal: Goal; proposal: Plan | null; planner_error?: string | null }>(
          `/organizations/${orgId}/goals/launch`,
          {
            title,
            description: goalContext.trim() || title,
            planning_context: goalContext.trim() || null,
            due_at: goalDueAt ? new Date(goalDueAt).toISOString() : null,
          },
        );
        setGoalInput("");
        setGoalContext("");
        setGoalDueAt("");
        setShowMoreOptions(false);
        await refreshWorkspace(orgId);
        if (res.proposal) {
          setNotice("作战计划已自动生成，确认无误后一键启动即可全自动推进");
        } else {
          setError(res.planner_error || "目标已保存，但规划服务暂时不可用，请检查模型配置后重试");
        }
      }
    } catch (cause) {
      setError(errorMessage(cause, "提交目标失败"));
    } finally {
      setBusy(false);
    }
  }

  async function approveAndLaunch(plan: Plan) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const res = await postJson<{ tasks: Task[] }>(
        `/organizations/${orgId}/plans/${plan.id}/approve-and-apply`,
        { expected_content_hash: plan.content_hash },
      );
      await refreshWorkspace(orgId);
      setNotice(`已启动自动执行：共 ${res.tasks.length} 个阶段，各环节将按依赖与自动质检接力推进`);
    } catch (cause) {
      setError(errorMessage(cause, "启动计划失败"));
    } finally {
      setBusy(false);
    }
  }

  async function generatePlanForDraftGoal(goal: Goal) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await postJson(`/organizations/${orgId}/goals/${goal.id}/plans`, {});
      await refreshWorkspace(orgId);
      setNotice("作战计划已生成，请确认并启动");
    } catch (cause) {
      setError(errorMessage(cause, "生成计划失败"));
    } finally {
      setBusy(false);
    }
  }

  async function submitRegenerate(plan: Plan) {
    const fb = regenFeedback.trim();
    if (!fb) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await postJson(`/organizations/${orgId}/plans/${plan.id}/regenerate`, { feedback: fb });
      setRegenPlanId("");
      setRegenFeedback("");
      await refreshWorkspace(orgId);
      setNotice("已按你的要求重新生成计划方案");
    } catch (cause) {
      setError(errorMessage(cause, "重新规划失败"));
    } finally {
      setBusy(false);
    }
  }

  async function submitGoalFeedback(goalId: string) {
    const fb = (feedbackByGoal[goalId] || "").trim();
    if (!fb) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await postJson(`/organizations/${orgId}/goals/${goalId}/feedback`, { feedback: fb });
      setFeedbackByGoal((prev) => ({ ...prev, [goalId]: "" }));
      await refreshWorkspace(orgId);
      setNotice("已创建修订任务并自动启动执行，完成后将自动更新最终交付报告");
    } catch (cause) {
      setError(errorMessage(cause, "提交修订意见失败"));
    } finally {
      setBusy(false);
    }
  }

  async function quickApproveRun(task: Task, run: LatestRun) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await postJson(`/organizations/${orgId}/tasks/${task.id}/execution-runs/${run.id}/approval`, {
        approved: true,
        reason: "指挥台一键批准执行",
      });
      await refreshWorkspace(orgId);
      setNotice("已批准执行，任务已恢复自动推进");
    } catch (cause) {
      setError(errorMessage(cause, "批准执行失败"));
    } finally {
      setBusy(false);
    }
  }

  async function quickRetryTask(task: Task, run: LatestRun | null) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      if (run && (run.status === "failed" || run.status === "cancelled")) {
        await postJson(`/organizations/${orgId}/execution-runs/${run.id}/retry`, {
          reason: "指挥台一键重试",
        });
      } else {
        await postJson(`/organizations/${orgId}/tasks/${task.id}/execution-runs`, {
          idempotency_key: crypto.randomUUID(),
        });
      }
      await refreshWorkspace(orgId);
      setNotice("已重新触发执行");
    } catch (cause) {
      setError(errorMessage(cause, "重试执行失败"));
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
          <div className="eyebrow">AUTONOMOUS AI COMPANY OS</div>
          <h1>给你的 AI 公司起个名字。</h1>
          <p>无需提前配置部门、岗位或 Agent。建好公司后直接下达目标，系统会自动拆解、装配团队并接力执行。</p>
          <form onSubmit={createOrganization} className="stack-form">
            <Field label="公司名称">
              <input
                autoFocus
                required
                value={orgName}
                onChange={(e) => setOrgName(e.target.value)}
                placeholder="例如：星海智能 / OrgOS Studio"
              />
            </Field>
            <Field label="一句话简介（可选）">
              <textarea
                value={orgDescription}
                onChange={(e) => setOrgDescription(e.target.value)}
                placeholder="这家公司主要解决什么问题？"
                rows={2}
              />
            </Field>
            <button type="submit" className="primary-button" disabled={busy}>
              {busy ? "正在创建…" : "进入指挥台 →"}
            </button>
          </form>
          <Notices error={error || orgsError} onClearError={() => setError("")} />
        </div>
      </main>
    );
  }

  return (
    <WorkbenchShell
      activePath="/"
      title={selectedOrg?.name ? `${selectedOrg.name} · 指挥台` : "指挥台"}
      inboxCount={inboxCount}
      workspaceSwitcher={
        <OrganizationSwitcher organizations={organizations} value={orgId} onChange={setOrgId} ariaLabel="切换公司" />
      }
      headerActions={
        <>
          {hasActiveWork && (
            <span className="live-sync-pill" role="status">
              <span className="live-sync-dot" aria-hidden="true" />
              自动推进中
            </span>
          )}
          <button
            type="button"
            className="icon-button"
            title="立即刷新"
            aria-label="立即刷新"
            onClick={() => void refreshWorkspace(orgId)}
          >
            <Icon name="refresh" size={15} />
          </button>
        </>
      }
    >
      <main className="content">
        <Notices
          error={error || orgsError}
          notice={notice}
          onClearError={() => setError("")}
          onClearNotice={() => setNotice("")}
        />

        {typeof inboxCount === "number" && inboxCount > 0 && (
          <div className="alert warning" style={{ marginBottom: 16 }}>
            <span>当前有 {inboxCount} 项需要你拍板的事项（审批、异常或新沉淀的成熟技能）。</span>
            <Link className="text-button" href={`/inbox?orgId=${encodeURIComponent(orgId)}`}>
              立即一键处理 →
            </Link>
          </div>
        )}

        <section className="composer-card" aria-label="下达新目标">
          <div className="composer-head">
            <div>
              <h2>告诉你的 AI 团队下一步要达成什么</h2>
              <p>输入一句话即可自动制定作战计划；确认开跑后，中间环节由系统自动分派、自动质检并接力推进至最终交付。</p>
            </div>
          </div>
          <form onSubmit={handleLaunch}>
            <div className="composer-input-row">
              <input
                required
                value={goalInput}
                disabled={busy}
                onChange={(e) => setGoalInput(e.target.value)}
                placeholder={
                  quickTaskMode
                    ? "输入单任务内容，提交后直接自动执行…"
                    : "例如：完成 Q3 产品定价与增长策略方案，并输出可执行落地清单"
                }
              />
              <button type="submit" className="primary-button" disabled={busy || !goalInput.trim()}>
                {busy ? "处理中…" : quickTaskMode ? "直接开跑 →" : "制定计划 →"}
              </button>
            </div>
            <div className="composer-footer">
              <div className="inline-action-bar">
                <button
                  type="button"
                  className="text-button"
                  onClick={() => setShowMoreOptions((prev) => !prev)}
                >
                  {showMoreOptions ? "收起更多选项" : "补充背景 / 截止日期"}
                </button>
                <label style={{ display: "inline-flex", alignItems: "center", gap: 6, cursor: "pointer" }}>
                  <input
                    type="checkbox"
                    checked={quickTaskMode}
                    onChange={(e) => setQuickTaskMode(e.target.checked)}
                  />
                  <span>跳过规划，作为单任务直接执行</span>
                </label>
              </div>
              <span>{workspace.agents.length} 个 Agent 就绪（缺岗位时自动按需装配）</span>
            </div>
            {showMoreOptions && (
              <div className="composer-extra">
                <Field label="补充要求或约束（可选）">
                  <textarea
                    rows={2}
                    value={goalContext}
                    onChange={(e) => setGoalContext(e.target.value)}
                    placeholder="例如：优先关注中小客户场景；结论附带量化指标"
                  />
                </Field>
                {!quickTaskMode && (
                  <Field label="期望完成日期（可选）">
                    <input type="date" value={goalDueAt} onChange={(e) => setGoalDueAt(e.target.value)} />
                  </Field>
                )}
              </div>
            )}
          </form>
        </section>

        {loading && !workspace.goals.length && !workspace.tasks.length ? (
          <div className="empty-state">正在同步组织进展…</div>
        ) : (
          <>
            <div className="autopilot-goal-list">
              {sortedGoals.map((goal) => {
                const goalPlans = workspace.plans.filter((p) => p.goal_id === goal.id);
                const pendingPlan = goalPlans.find((p) => p.status === "pending_approval") || null;
                const goalTasks = workspace.tasks.filter((t) => t.goal_id === goal.id);
                const doneCount = goalTasks.filter((t) => t.status === "done").length;
                const activeTaskCount = goalTasks.filter((t) => t.status !== "cancelled").length;
                const pct = activeTaskCount ? Math.round((doneCount / activeTaskCount) * 100) : 0;
                const hasAttention = goalTasks.some((t) => t.status === "needs_attention");

                return (
                  <article
                    key={goal.id}
                    className={
                      pendingPlan
                        ? "autopilot-goal-card needs-decision"
                        : goal.status === "completed"
                          ? "autopilot-goal-card completed-goal"
                          : "autopilot-goal-card"
                    }
                  >
                    <div className="autopilot-goal-top">
                      <div>
                        <div className="eyebrow">
                          {pendingPlan
                            ? "PLAN READY · 待你一键启动"
                            : goal.status === "completed"
                              ? "GOAL DELIVERED"
                              : "AUTOPILOT GOAL"}
                        </div>
                        <h3>{goal.title}</h3>
                        {goal.description && goal.description !== goal.title && <p>{goal.description}</p>}
                      </div>
                      <StatusBadge
                        status={hasAttention ? "needs_attention" : goal.status === "in_progress" ? "running" : goal.status}
                        label={hasAttention ? "有环节待介入" : goalStatusLabel[goal.status] || goal.status}
                        dot={goal.status === "in_progress" && !hasAttention}
                      />
                    </div>

                    {pendingPlan && (
                      <div className="plan-preview-box">
                        <div>
                          <strong>{pendingPlan.title}</strong>
                          <p style={{ margin: "4px 0 0", fontSize: 13, color: "var(--orgos-muted)" }}>
                            {pendingPlan.summary}
                            {" · "}
                            {pendingPlan.provider === "mock" ? "本地规划器" : pendingPlan.model}
                          </p>
                        </div>
                        <div className="plan-step-list">
                          {pendingPlan.tasks.map((step, idx) => (
                            <div className="plan-step-row" key={`${pendingPlan.id}-${idx}`}>
                              <span className="plan-step-index">{idx + 1}</span>
                              <div className="plan-step-body">
                                <strong>{step.title}</strong>
                                <small>{step.description}</small>
                                <div className="plan-step-tags">
                                  <span className="plan-step-tag">
                                    {step.owner_role_code
                                      ? roleByCode.get(step.owner_role_code)?.name || step.owner_role_code
                                      : "自动装配执行 Agent"}
                                  </span>
                                  <span className="plan-step-tag">
                                    {riskLabel[step.risk_level || "low"] || step.risk_level || "低风险"}
                                  </span>
                                  {step.depends_on && step.depends_on.length > 0 && (
                                    <span className="plan-step-tag">
                                      接力自步骤 {step.depends_on.map((d) => d + 1).join("、")}
                                    </span>
                                  )}
                                </div>
                              </div>
                            </div>
                          ))}
                        </div>

                        {regenPlanId === pendingPlan.id ? (
                          <div className="inline-feedback-row">
                            <input
                              autoFocus
                              value={regenFeedback}
                              disabled={busy}
                              onChange={(e) => setRegenFeedback(e.target.value)}
                              placeholder="告诉 AI 怎么调整计划（例如：精简成 2 步、增加风险评估环节）"
                            />
                            <button
                              type="button"
                              className="primary-button compact"
                              disabled={busy || !regenFeedback.trim()}
                              onClick={() => void submitRegenerate(pendingPlan)}
                            >
                              重新生成
                            </button>
                            <button
                              type="button"
                              className="secondary-button compact"
                              disabled={busy}
                              onClick={() => {
                                setRegenPlanId("");
                                setRegenFeedback("");
                              }}
                            >
                              取消
                            </button>
                          </div>
                        ) : (
                          <div className="inline-action-bar">
                            <button
                              type="button"
                              className="primary-button"
                              disabled={busy}
                              onClick={() => void approveAndLaunch(pendingPlan)}
                            >
                              {busy ? "正在启动…" : "确认并自动执行 →"}
                            </button>
                            <button
                              type="button"
                              className="secondary-button"
                              disabled={busy}
                              onClick={() => {
                                setRegenPlanId(pendingPlan.id);
                                setRegenFeedback("");
                              }}
                            >
                              一句话调整计划
                            </button>
                          </div>
                        )}
                      </div>
                    )}

                    {!pendingPlan && goal.status === "draft" && !goalTasks.length && (
                      <div className="inline-action-bar">
                        <button
                          type="button"
                          className="primary-button compact"
                          disabled={busy}
                          onClick={() => void generatePlanForDraftGoal(goal)}
                        >
                          生成作战计划 →
                        </button>
                      </div>
                    )}

                    {goalTasks.length > 0 && (
                      <>
                        <div className="progress-wrap">
                          <div className="progress-label">
                            <span>
                              阶段推进（已完成 {doneCount} / {activeTaskCount}）
                            </span>
                            <strong>{pct}%</strong>
                          </div>
                          <div className="progress-track">
                            <div style={{ width: `${pct}%` }} />
                          </div>
                        </div>

                        <div className="task-pipeline-grid">
                          {goalTasks.map((task, idx) => {
                            const agent = task.owner_agent_id ? agentById.get(task.owner_agent_id) : null;
                            const role = task.owner_role_id ? roleById.get(task.owner_role_id) : null;
                            const qa = task.auto_qa_report_json;
                            return (
                              <button
                                type="button"
                                key={task.id}
                                className="task-step-pill"
                                onClick={() => setSelectedTaskId(task.id)}
                              >
                                <div className="task-step-pill-head">
                                  <small>步骤 {idx + 1}</small>
                                  <StatusBadge
                                    status={task.status}
                                    label={taskStatusLabel[task.status] || task.status}
                                    dot={task.status === "running"}
                                  />
                                </div>
                                <strong>{task.title}</strong>
                                <small>
                                  {agent?.display_name || role?.name || "待分派"}
                                  {qa ? ` · Auto-QA ${qa.score}分` : ""}
                                </small>
                              </button>
                            );
                          })}
                        </div>
                      </>
                    )}

                    {goal.status === "completed" && goal.final_summary_markdown && (
                      <div className="goal-deliverable-box">
                        <div className="panel-heading" style={{ marginBottom: 0 }}>
                          <div>
                            <strong>最终交付报告</strong>
                            <small style={{ display: "block", color: "var(--orgos-muted)" }}>
                              所有阶段已通过自动质检并汇总完成；点击上方任意步骤可查阅原始产物
                            </small>
                          </div>
                        </div>
                        <pre>{goal.final_summary_markdown}</pre>
                        <div className="inline-feedback-row">
                          <input
                            value={feedbackByGoal[goal.id] || ""}
                            disabled={busy}
                            onChange={(e) =>
                              setFeedbackByGoal((prev) => ({ ...prev, [goal.id]: e.target.value }))
                            }
                            placeholder="对最终结果有修改建议？输入一句话，团队将自动返工并更新报告…"
                          />
                          <button
                            type="button"
                            className="secondary-button compact"
                            disabled={busy || !(feedbackByGoal[goal.id] || "").trim()}
                            onClick={() => void submitGoalFeedback(goal.id)}
                          >
                            自动返工 →
                          </button>
                        </div>
                      </div>
                    )}
                  </article>
                );
              })}
            </div>

            {!sortedGoals.length && !standaloneTasks.length && (
              <div className="empty-state">
                在上方输入你的第一个经营目标，OrgOS 将自动完成计划拆解、Agent 装配、自动质检与终稿交付。
              </div>
            )}

            {standaloneTasks.length > 0 && (
              <section className="panel-card" style={{ marginTop: 20 }}>
                <div className="panel-heading">
                  <div>
                    <h2>直接执行的单任务</h2>
                    <p>{standaloneTasks.length} 项独立任务 · 点击查看产物与质检结果</p>
                  </div>
                </div>
                <div className="task-pipeline-grid">
                  {standaloneTasks.map((task) => {
                    const agent = task.owner_agent_id ? agentById.get(task.owner_agent_id) : null;
                    return (
                      <button
                        type="button"
                        key={task.id}
                        className="task-step-pill"
                        onClick={() => setSelectedTaskId(task.id)}
                      >
                        <div className="task-step-pill-head">
                          <small>{riskLabel[task.risk_level] || task.risk_level}</small>
                          <StatusBadge
                            status={task.status}
                            label={taskStatusLabel[task.status] || task.status}
                            dot={task.status === "running"}
                          />
                        </div>
                        <strong>{task.title}</strong>
                        <small>
                          {agent?.display_name || "待分派"}
                          {task.auto_qa_report_json ? ` · QA ${task.auto_qa_report_json.score}分` : ""}
                        </small>
                      </button>
                    );
                  })}
                </div>
              </section>
            )}
          </>
        )}
      </main>

      <SideDrawer
        open={Boolean(selectedTask)}
        onClose={() => setSelectedTaskId("")}
        size="md"
        eyebrow="STAGE INSPECTOR"
        title={selectedTask?.title || "任务详情"}
        subtitle={
          selectedTask
            ? `${selectedTask.owner_agent_id ? agentById.get(selectedTask.owner_agent_id)?.display_name || "Agent" : "待分派"} · ${riskLabel[selectedTask.risk_level] || selectedTask.risk_level}`
            : undefined
        }
        badge={
          selectedTask ? (
            <StatusBadge
              status={selectedTask.status}
              label={taskStatusLabel[selectedTask.status] || selectedTask.status}
              dot={selectedTask.status === "running"}
            />
          ) : undefined
        }
      >
        {selectedTask && (
          <div style={{ display: "grid", gap: 16 }}>
            {selectedTask.description && (
              <section className="drawer-section">
                <h3>任务说明</h3>
                <p style={{ margin: 0, fontSize: 13, lineHeight: 1.6 }}>{selectedTask.description}</p>
              </section>
            )}

            {selectedTask.status === "needs_attention" && (
              <div className="alert warning">
                <div>
                  <strong>需要介入：</strong>
                  <span>{selectedTask.attention_reason || "请检查运行状态或人工触发重试"}</span>
                </div>
                <div className="inline-action-bar" style={{ marginTop: 8 }}>
                  {selectedTaskRun?.status === "awaiting_approval" && (
                    <button
                      type="button"
                      className="primary-button compact"
                      disabled={busy}
                      onClick={() => void quickApproveRun(selectedTask, selectedTaskRun)}
                    >
                      批准并继续执行
                    </button>
                  )}
                  {selectedTaskRun?.status !== "awaiting_approval" && (
                    <button
                      type="button"
                      className="primary-button compact"
                      disabled={busy}
                      onClick={() => void quickRetryTask(selectedTask, selectedTaskRun)}
                    >
                      立即重新执行
                    </button>
                  )}
                </div>
              </div>
            )}

            {selectedTask.auto_qa_report_json && (
              <section className="qa-report-box">
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <strong>Auto-QA 自动质检报告</strong>
                  <StatusBadge
                    status={selectedTask.auto_qa_report_json.passed ? "done" : "needs_attention"}
                    label={`${selectedTask.auto_qa_report_json.passed ? "通过" : "未通过"} · ${selectedTask.auto_qa_report_json.score}分`}
                  />
                </div>
                <span>{selectedTask.auto_qa_report_json.summary}</span>
                {selectedTask.auto_qa_report_json.revision_guidance && (
                  <small>改进建议：{selectedTask.auto_qa_report_json.revision_guidance}</small>
                )}
              </section>
            )}

            {selectedTask.status === "review" ? (
              <TaskAcceptancePanel
                organizationId={orgId}
                taskId={selectedTask.id}
                onCompleted={async (msg) => {
                  await refreshWorkspace(orgId);
                  setNotice(msg);
                }}
              />
            ) : selectedTaskDeliverable ? (
              <section className="drawer-section">
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <h3>最新交付物</h3>
                  <code style={{ fontSize: 12 }}>SHA-256 · {selectedTaskDeliverable.content_hash.slice(0, 12)}</code>
                </div>
                <div className="goal-deliverable-box">
                  <pre>{selectedTaskDeliverable.content}</pre>
                </div>
              </section>
            ) : (
              <p className="muted">
                {selectedTask.status === "running"
                  ? "Agent 正在后台执行，产出交付物后将自动进行质检并实时刷新…"
                  : "当前暂无交付物记录。"}
              </p>
            )}

            {selectedTaskRun && (
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", fontSize: 12, color: "var(--orgos-muted)" }}>
                <span>
                  Run {selectedTaskRun.id.slice(0, 8)} · 状态 {selectedTaskRun.status}
                  {selectedTaskRun.error_message ? ` · ${selectedTaskRun.error_message}` : ""}
                </span>
                <Link
                  className="text-button"
                  href={`/settings?orgId=${encodeURIComponent(orgId)}&tab=runtime&runId=${encodeURIComponent(selectedTaskRun.id)}`}
                >
                  查看底层运行事件 →
                </Link>
              </div>
            )}
          </div>
        )}
      </SideDrawer>
    </WorkbenchShell>
  );
}
