"use client";

import Link from "next/link";
import { FormEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Icon } from "../../components/icon";
import { OrganizationSwitcher } from "../../components/organization-switcher";
import { Field, Notices, PageHeader, SegmentedTabs } from "../../components/page-parts";
import { SideDrawer } from "../../components/side-drawer";
import { StatusBadge } from "../../components/status-badge";
import { WorkbenchShell } from "../../components/workbench-shell";
import { apiJson, errorMessage, postJson } from "../../lib/api";
import { patchQuery, readQueryParam, useOrganizations } from "../../lib/use-organizations";

type Goal = {
  id: string;
  title: string;
  description: string;
  status: string;
  success_metrics: Array<{ name?: string; target?: string | number }>;
  due_at?: string | null;
};
type Role = { id: string; name: string; code: string; responsibility: string };
type PlanTask = {
  title: string;
  description: string;
  owner_role_code: string | null;
  acceptance_criteria: string[];
  depends_on: number[];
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
type Draft = Omit<Plan, "id" | "goal_id" | "status" | "provider" | "model" | "content_hash" | "applied_task_ids">;
type PlanningTab = "goals" | "plans";

const planStatusLabel: Record<string, string> = {
  pending_approval: "待审批",
  approved: "已批准",
  rejected: "已拒绝",
  applied: "已落地",
};

export default function PlanningPage() {
  const { organizations, orgId, setOrgId, loading: orgsLoading, error: orgsError } = useOrganizations();
  const loadSeq = useRef(0);

  const [tab, setTab] = useState<PlanningTab>("goals");
  const [goals, setGoals] = useState<Goal[]>([]);
  const [roles, setRoles] = useState<Role[]>([]);
  const [plans, setPlans] = useState<Plan[]>([]);
  const [showGoalForm, setShowGoalForm] = useState(false);
  const [showGenerateDrawer, setShowGenerateDrawer] = useState(false);
  const [drawerError, setDrawerError] = useState("");

  const [goalId, setGoalId] = useState("");
  const [context, setContext] = useState("");
  const [selectedId, setSelectedId] = useState("");
  const [requestedPlanId, setRequestedPlanId] = useState("");
  const [draft, setDraft] = useState<Draft | null>(null);
  const [comment, setComment] = useState("");

  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => {
    const requestedTab = readQueryParam("tab");
    const proposal = readQueryParam("proposalId");
    if (proposal) {
      setRequestedPlanId(proposal);
      setTab("plans");
    } else if (requestedTab === "goals" || requestedTab === "plans") {
      setTab(requestedTab);
    }
  }, []);

  const switchTab = (next: PlanningTab) => {
    setTab(next);
    patchQuery({ tab: next, ...(next === "goals" ? { proposalId: null } : {}) });
  };

  const refresh = useCallback(async (id: string, preferredPlanId?: string) => {
    if (!id) return;
    const seq = ++loadSeq.current;
    const root = `/organizations/${id}`;
    const [nextGoals, nextRoles, nextPlans] = await Promise.all([
      apiJson<Goal[]>(`${root}/goals`),
      apiJson<Role[]>(`${root}/roles`),
      apiJson<Plan[]>(`${root}/plans`),
    ]);
    if (seq !== loadSeq.current) return;
    setGoals(nextGoals);
    setRoles(nextRoles);
    setPlans(nextPlans);
    setGoalId((current) => (current && nextGoals.some((g) => g.id === current) ? current : (nextGoals[0]?.id || "")));
    setSelectedId((current) => {
      const target = preferredPlanId || requestedPlanId || current;
      return target && nextPlans.some((p) => p.id === target) ? target : (nextPlans[0]?.id || "");
    });
    if (requestedPlanId && nextPlans.some((p) => p.id === requestedPlanId)) setRequestedPlanId("");
  }, [requestedPlanId]);

  useEffect(() => {
    setGoals([]);
    setRoles([]);
    setPlans([]);
    setGoalId("");
    setSelectedId("");
    setDraft(null);
    setComment("");
    setShowGoalForm(false);
    setShowGenerateDrawer(false);
    setDrawerError("");
    setError("");
    setNotice("");
    if (!orgId) {
      setLoading(false);
      return;
    }
    setLoading(true);
    let active = true;
    refresh(orgId)
      .catch((cause) => { if (active) setError(errorMessage(cause, "加载目标与计划失败")); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [orgId, refresh]);

  const selectedPlan = plans.find((plan) => plan.id === selectedId) || null;
  useEffect(() => {
    if (!selectedPlan) {
      setDraft(null);
      return;
    }
    setDraft({
      title: selectedPlan.title,
      goal_interpretation: selectedPlan.goal_interpretation,
      summary: selectedPlan.summary,
      assumptions: [...selectedPlan.assumptions],
      risks: [...selectedPlan.risks],
      tasks: selectedPlan.tasks.map((task) => ({
        ...task,
        acceptance_criteria: [...task.acceptance_criteria],
        depends_on: [...task.depends_on],
      })),
    });
  }, [selectedId, selectedPlan?.content_hash]);

  const roleOptions = useMemo(() => roles.map((role) => ({ code: role.code, label: role.name })), [roles]);
  const pendingPlanCount = useMemo(() => plans.filter((p) => p.status === "pending_approval").length, [plans]);

  async function act(action: () => Promise<void>, message: string) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await action();
      setNotice(message);
    } catch (cause) {
      setError(errorMessage(cause));
    } finally {
      setBusy(false);
    }
  }

  async function createGoal(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const formEl = event.currentTarget;
    const form = new FormData(formEl);
    setBusy(true);
    setDrawerError("");
    setError("");
    setNotice("");
    try {
      const created = await postJson<Goal>(`/organizations/${orgId}/goals`, {
        title: form.get("title"),
        description: form.get("description"),
        success_metrics: String(form.get("success_metrics") || "")
          .split("\n")
          .map((line) => line.trim())
          .filter(Boolean)
          .map((name) => ({ name })),
        due_at: form.get("due_at") ? new Date(String(form.get("due_at"))).toISOString() : null,
      });
      await refresh(orgId);
      setGoalId(created.id);
      formEl.reset();
      setShowGoalForm(false);
      setNotice("经营目标已创建，可直接为其生成 AI 计划");
    } catch (cause) {
      setDrawerError(errorMessage(cause, "创建经营目标失败"));
    } finally {
      setBusy(false);
    }
  }

  async function generate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!goalId) return;
    setBusy(true);
    setDrawerError("");
    setError("");
    setNotice("");
    try {
      const plan = await postJson<Plan>(`/organizations/${orgId}/goals/${goalId}/plans`, {
        planning_context: context.trim() || null,
      });
      await refresh(orgId, plan.id);
      setContext("");
      setShowGenerateDrawer(false);
      switchTab("plans");
      setNotice("AI 计划已生成，请审阅后再审批");
    } catch (cause) {
      setDrawerError(errorMessage(cause, "生成 AI 计划失败"));
    } finally {
      setBusy(false);
    }
  }

  async function saveRevision() {
    if (!draft || !selectedPlan) return;
    await act(async () => {
      const updated = await postJson<Plan>(`/organizations/${orgId}/plans/${selectedPlan.id}/revise`, draft);
      await refresh(orgId, updated.id);
    }, "计划修改已保存，新版本需要重新审批");
  }

  async function decide(decision: "approve" | "reject") {
    if (!selectedPlan) return;
    await act(async () => {
      await postJson(`/organizations/${orgId}/plans/${selectedPlan.id}/decision`, {
        decision,
        expected_content_hash: selectedPlan.content_hash,
        comment: comment.trim() || null,
      });
      setComment("");
      await refresh(orgId, selectedPlan.id);
    }, decision === "approve" ? "计划已批准，现在可以落地为正式任务" : "计划已拒绝");
  }

  async function apply() {
    if (!selectedPlan) return;
    await act(async () => {
      await postJson(`/organizations/${orgId}/plans/${selectedPlan.id}/apply`, {});
      await refresh(orgId, selectedPlan.id);
    }, "计划已落地为正式任务，可前往「任务」页分派与启动执行");
  }

  function updateTask(index: number, patch: Partial<PlanTask>) {
    setDraft((current) => (
      current
        ? { ...current, tasks: current.tasks.map((task, i) => (i === index ? { ...task, ...patch } : task)) }
        : current
    ));
  }

  if (orgsLoading || (loading && !goals.length && !plans.length)) {
    return <main className="loading">正在加载目标与计划…</main>;
  }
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
      activePath="/planning"
      workspaceSwitcher={<OrganizationSwitcher organizations={organizations} value={orgId} onChange={setOrgId} ariaLabel="切换公司" />}
      headerActions={
        <button type="button" className="icon-button" title="刷新数据" aria-label="刷新数据" onClick={() => void refresh(orgId)}>
          <Icon name="refresh" size={15} />
        </button>
      }
    >
      <main className="content">
        <PageHeader
          eyebrow="GOAL → PLAN → APPROVAL → TASKS"
          title="目标与计划"
          detail="先定义经营目标与成功指标，再由 AI 生成任务分解方案并经人工审批落地为正式任务。"
          actions={
            <>
              <button
                type="button"
                className="secondary-button compact"
                disabled={!goals.length}
                onClick={() => { setDrawerError(""); setShowGenerateDrawer(true); }}
              >
                生成 AI 计划
              </button>
              <button
                type="button"
                className="primary-button compact"
                onClick={() => { setDrawerError(""); setShowGoalForm(true); }}
              >
                ＋ 新建目标
              </button>
            </>
          }
        />

        <SegmentedTabs
          label="目标与计划视图"
          value={tab}
          onChange={switchTab}
          tabs={[
            { id: "goals", label: "经营目标", count: goals.length },
            { id: "plans", label: "计划审批", count: pendingPlanCount || plans.length },
          ]}
        />

        <Notices error={error || orgsError} notice={notice} onClearError={() => setError("")} onClearNotice={() => setNotice("")} />

        {tab === "goals" && (
          <>
            {goals.length ? (
              <div className="goal-list">
                {goals.map((goal) => {
                  const relatedPlans = plans.filter((p) => p.goal_id === goal.id);
                  return (
                    <article className="panel-card goal-card" key={goal.id}>
                      <div className="goal-card-top">
                        <span className="goal-icon" aria-hidden="true">◎</span>
                        <StatusBadge status={goal.status} label={goal.status} />
                      </div>
                      <h2>{goal.title}</h2>
                      <p>{goal.description}</p>
                      {goal.success_metrics.length > 0 && (
                        <div className="criteria">
                          <strong>成功指标</strong>
                          {goal.success_metrics.map((metric, i) => <span key={i}>✓ {metric.name || metric.target}</span>)}
                        </div>
                      )}
                      <div className="goal-card-actions">
                        <small className="muted">
                          {goal.due_at ? `截止 ${new Date(goal.due_at).toLocaleDateString()}` : "未设置截止日期"}
                          {relatedPlans.length > 0 ? ` · ${relatedPlans.length} 份计划提案` : ""}
                        </small>
                        <button
                          type="button"
                          className="secondary-button compact"
                          onClick={() => {
                            setGoalId(goal.id);
                            setDrawerError("");
                            setShowGenerateDrawer(true);
                          }}
                        >
                          生成 AI 计划 →
                        </button>
                      </div>
                    </article>
                  );
                })}
              </div>
            ) : (
              <div className="empty-state">
                还没有经营目标。点击右上角「＋ 新建目标」明确公司希望交付的结果。
              </div>
            )}
          </>
        )}

        {tab === "plans" && (
          <div className="planning-layout">
              <section className="panel-card plan-inbox">
                <div className="panel-heading">
                  <div><h2>计划提案</h2><p>{plans.length} 份提案</p></div>
                  <button type="button" className="text-button" onClick={() => void refresh(orgId)}>刷新</button>
                </div>
                {plans.length ? plans.map((plan) => (
                  <button
                    type="button"
                    key={plan.id}
                    className={plan.id === selectedId ? "proposal-item selected" : "proposal-item"}
                    onClick={() => setSelectedId(plan.id)}
                  >
                    <strong>{plan.title}</strong>
                    <span>{planStatusLabel[plan.status] || plan.status}</span>
                    <small>{plan.tasks.length} 个任务 · {plan.provider} / {plan.model}</small>
                  </button>
                )) : <div className="empty-state">还没有计划提案。</div>}
              </section>

              <section className="panel-card plan-detail">
                {selectedPlan && draft ? (
                  <>
                    <div className="panel-heading">
                      <div>
                        <div className="eyebrow">PLAN REVIEW</div>
                        <h2>{selectedPlan.title}</h2>
                        <p>内容指纹 {selectedPlan.content_hash.slice(0, 12)}…</p>
                      </div>
                      <StatusBadge
                        status={selectedPlan.status === "pending_approval" ? "pending_review" : selectedPlan.status}
                        label={planStatusLabel[selectedPlan.status] || selectedPlan.status}
                      />
                    </div>
                    <Field label="计划标题">
                      <input value={draft.title} disabled={selectedPlan.status !== "pending_approval"} onChange={(e) => setDraft({ ...draft, title: e.target.value })} />
                    </Field>
                    <Field label="目标理解">
                      <textarea rows={3} value={draft.goal_interpretation} disabled={selectedPlan.status !== "pending_approval"} onChange={(e) => setDraft({ ...draft, goal_interpretation: e.target.value })} />
                    </Field>
                    <Field label="计划摘要">
                      <textarea rows={3} value={draft.summary} disabled={selectedPlan.status !== "pending_approval"} onChange={(e) => setDraft({ ...draft, summary: e.target.value })} />
                    </Field>
                    <div className="review-block">
                      <h3>任务分解与岗位分配</h3>
                      <p>修改任何内容都会生成新哈希，之前的审批不能复用。</p>
                      {draft.tasks.map((task, index) => (
                        <article className="draft-task" key={index}>
                          <div className="draft-task-head">
                            <strong>{index + 1}. {task.title}</strong>
                            <span className="pill neutral">
                              {task.depends_on.length ? `依赖 ${task.depends_on.map((d) => d + 1).join(", ")}` : "无前置依赖"}
                            </span>
                          </div>
                          <Field label="任务名称">
                            <input value={task.title} disabled={selectedPlan.status !== "pending_approval"} onChange={(e) => updateTask(index, { title: e.target.value })} />
                          </Field>
                          <Field label="任务说明">
                            <textarea rows={2} value={task.description} disabled={selectedPlan.status !== "pending_approval"} onChange={(e) => updateTask(index, { description: e.target.value })} />
                          </Field>
                          <Field label="建议负责岗位">
                            <select value={task.owner_role_code || ""} disabled={selectedPlan.status !== "pending_approval"} onChange={(e) => updateTask(index, { owner_role_code: e.target.value || null })}>
                              <option value="">暂不分配</option>
                              {roleOptions.map((role) => <option key={role.code} value={role.code}>{role.label}</option>)}
                            </select>
                          </Field>
                          <Field label="验收标准（每行一项）">
                            <textarea
                              rows={2}
                              value={task.acceptance_criteria.join("\n")}
                              disabled={selectedPlan.status !== "pending_approval"}
                              onChange={(e) => updateTask(index, { acceptance_criteria: e.target.value.split("\n").map((line) => line.trim()).filter(Boolean) })}
                            />
                          </Field>
                        </article>
                      ))}
                    </div>
                    <div className="review-block">
                      <h3>前提假设</h3>
                      <p>{selectedPlan.assumptions.length ? selectedPlan.assumptions.join("；") : "无"}</p>
                      <h3>风险提示</h3>
                      <p>{selectedPlan.risks.length ? selectedPlan.risks.join("；") : "无"}</p>
                    </div>
                    {selectedPlan.status === "pending_approval" && (
                      <>
                        <Field label="审批意见（可选）">
                          <textarea rows={2} maxLength={2000} value={comment} onChange={(e) => setComment(e.target.value)} placeholder="记录审批依据、修改要求或拒绝原因" />
                        </Field>
                        <div className="approval-actions">
                          <button type="button" className="secondary-button" disabled={busy} onClick={() => void saveRevision()}>保存修改</button>
                          <button type="button" className="danger-button" disabled={busy} onClick={() => void decide("reject")}>拒绝计划</button>
                          <button type="button" className="primary-button" disabled={busy} onClick={() => void decide("approve")}>批准此版本</button>
                        </div>
                      </>
                    )}
                    {selectedPlan.status === "approved" && (
                      <div className="approval-actions">
                        <button type="button" className="primary-button" disabled={busy} onClick={() => void apply()}>批准已完成，生成正式任务</button>
                      </div>
                    )}
                    {selectedPlan.status === "applied" && (
                      <div className="alert success" role="status">
                        <span>已生成 {selectedPlan.applied_task_ids.length} 个正式任务，当前处于待分派状态。</span>
                        <Link className="text-button" href={`/tasks?orgId=${encodeURIComponent(orgId)}`}>前往任务页分派 →</Link>
                      </div>
                    )}
                    <div className="hash-note">审批绑定 SHA-256：{selectedPlan.content_hash}</div>
                  </>
                ) : (
                  <div className="empty-state">选择一份计划提案，或点击右上角「生成 AI 计划」为经营目标创建新方案。</div>
                )}
              </section>
            </div>
        )}

        <footer className="footer-note">OrgOS · 计划生成不等于任务执行 · 正式任务创建必须经过人工审批</footer>
      </main>

      <SideDrawer
        open={showGoalForm}
        onClose={() => setShowGoalForm(false)}
        size="sm"
        eyebrow="NEW BUSINESS GOAL"
        title="创建经营目标"
        subtitle="明确预期结果和可衡量的成功指标。"
        busy={busy}
        footer={
          <>
            <button type="button" className="secondary-button" disabled={busy} onClick={() => setShowGoalForm(false)}>取消</button>
            <button type="submit" form="create-goal-drawer-form" className="primary-button" disabled={busy}>
              {busy ? "创建中…" : "创建目标"}
            </button>
          </>
        }
      >
        <Notices error={drawerError} onClearError={() => setDrawerError("")} />
        <form id="create-goal-drawer-form" onSubmit={createGoal} className="drawer-form-grid">
          <Field label="目标名称"><input autoFocus name="title" required placeholder="例如：完成 OrgOS 首个可用版本" /></Field>
          <Field label="目标描述"><textarea name="description" required rows={3} placeholder="为什么要做？希望带来什么业务结果？" /></Field>
          <Field label="成功指标（每行一项）"><textarea name="success_metrics" rows={3} placeholder={"完成 1 个端到端业务流程\n关键操作有审计记录"} /></Field>
          <Field label="截止日期"><input name="due_at" type="date" /></Field>
        </form>
      </SideDrawer>

      <SideDrawer
        open={showGenerateDrawer}
        onClose={() => setShowGenerateDrawer(false)}
        size="sm"
        eyebrow="AI PLANNING"
        title="生成 AI 计划"
        subtitle="基于目标、成功指标与当前组织岗位生成任务分解草案；生成后仍需人工审批才会创建正式任务。"
        busy={busy}
        footer={
          <>
            <button type="button" className="secondary-button" disabled={busy} onClick={() => setShowGenerateDrawer(false)}>取消</button>
            <button type="submit" form="generate-plan-drawer-form" className="primary-button" disabled={busy || !goalId}>
              {busy ? "正在生成…" : "生成计划草案"}
            </button>
          </>
        }
      >
        <Notices error={drawerError} onClearError={() => setDrawerError("")} />
        <form id="generate-plan-drawer-form" onSubmit={generate} className="drawer-form-grid">
          <Field label="选择经营目标">
            <select required value={goalId} onChange={(e) => setGoalId(e.target.value)}>
              <option value="">选择一个目标…</option>
              {goals.map((goal) => <option key={goal.id} value={goal.id}>{goal.title}</option>)}
            </select>
          </Field>
          <Field label="补充背景与约束（可选）">
            <textarea rows={4} value={context} onChange={(e) => setContext(e.target.value)} placeholder="例如：先完成最小可用版本；关键步骤需人工验收…" />
          </Field>
        </form>
      </SideDrawer>
    </WorkbenchShell>
  );
}
