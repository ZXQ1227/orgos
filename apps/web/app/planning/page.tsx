"use client";

import { apiFetch } from "../../lib/api";
import { WorkbenchShell } from "../../components/workbench-shell";

import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";

type Organization = { id: string; name: string };
type Goal = { id: string; title: string; description: string; success_metrics: Array<{ name?: string; target?: string | number }> };
type Role = { id: string; name: string; code: string; responsibility: string };
type PlanTask = { title: string; description: string; owner_role_code: string | null; acceptance_criteria: string[]; depends_on: number[] };
type Plan = { id: string; goal_id: string; status: string; provider: string; model: string; title: string; goal_interpretation: string; summary: string; assumptions: string[]; risks: string[]; tasks: PlanTask[]; content_hash: string; applied_task_ids: string[] };
type Draft = Omit<Plan, "id" | "goal_id" | "status" | "provider" | "model" | "content_hash" | "applied_task_ids">;

async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await apiFetch(`/api/orgos/api/v1${path}`, { ...init, headers: { "Content-Type": "application/json", ...(init?.headers || {}) } });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body.detail || `请求失败 (${response.status})`);
  return body as T;
}

export default function PlanningPage() {
  const [organizations, setOrganizations] = useState<Organization[]>([]);
  const [orgId, setOrgId] = useState("");
  const [goals, setGoals] = useState<Goal[]>([]);
  const [roles, setRoles] = useState<Role[]>([]);
  const [plans, setPlans] = useState<Plan[]>([]);
  const [goalId, setGoalId] = useState("");
  const [context, setContext] = useState("");
  const [selectedId, setSelectedId] = useState("");
  const [requestedPlanId, setRequestedPlanId] = useState("");
  const [draft, setDraft] = useState<Draft | null>(null);
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const selectedPlan = plans.find((plan) => plan.id === selectedId) || null;
  const refresh = useCallback(async (id: string) => {
    if (!id) return;
    const root = `/organizations/${id}`;
    const [g, r, p] = await Promise.all([
      api<Goal[]>(`${root}/goals`),
      api<Role[]>(`${root}/roles`),
      api<Plan[]>(`${root}/plans`),
    ]);
    setGoals(g); setRoles(r); setPlans(p);
    setGoalId((current) => current || g[0]?.id || "");
    setSelectedId((current) => requestedPlanId && p.some((item) => item.id === requestedPlanId) ? requestedPlanId : (current && p.some((item) => item.id === current) ? current : (p[0]?.id || "")));
    if (requestedPlanId && p.some((item) => item.id === requestedPlanId)) setRequestedPlanId("");
  }, [requestedPlanId]);

  useEffect(() => {
    let active = true;
    const params = new URLSearchParams(window.location.search);
    const requestedOrgId = params.get("orgId") || "";
    setRequestedPlanId(params.get("proposalId") || "");
    api<Organization[]>("/organizations").then((items) => {
      if (!active) return;
      setOrganizations(items);
      setOrgId(items.find((item) => item.id === requestedOrgId)?.id || items[0]?.id || "");
    }).catch((e: Error) => { if (active) setError(e.message); }).finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    if (!orgId) return;
    let active = true;
    refresh(orgId).catch((e: Error) => { if (active) setError(e.message); });
    return () => { active = false; };
  }, [orgId, refresh]);

  useEffect(() => {
    if (!selectedPlan) { setDraft(null); return; }
    setDraft({
      title: selectedPlan.title,
      goal_interpretation: selectedPlan.goal_interpretation,
      summary: selectedPlan.summary,
      assumptions: [...selectedPlan.assumptions],
      risks: [...selectedPlan.risks],
      tasks: selectedPlan.tasks.map((task) => ({ ...task, acceptance_criteria: [...task.acceptance_criteria], depends_on: [...task.depends_on] })),
    });
  }, [selectedId, selectedPlan?.content_hash]);

  const roleOptions = useMemo(() => roles.map((role) => ({ code: role.code, label: role.name })), [roles]);

  async function act(action: () => Promise<void>, message: string) {
    setBusy(true); setError(""); setNotice("");
    try { await action(); setNotice(message); }
    catch (e) { setError(e instanceof Error ? e.message : "操作失败"); }
    finally { setBusy(false); }
  }

  async function generate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    await act(async () => {
      const plan = await api<Plan>(`/organizations/${orgId}/goals/${goalId}/plans`, { method: "POST", body: JSON.stringify({ planning_context: context || null }) });
      await refresh(orgId); setSelectedId(plan.id); setContext("");
    }, "AI 计划已生成，请审阅后再审批");
  }

  async function saveRevision() {
    if (!draft || !selectedPlan) return;
    await act(async () => {
      const updated = await api<Plan>(`/organizations/${orgId}/plans/${selectedPlan.id}/revise`, { method: "POST", body: JSON.stringify(draft) });
      await refresh(orgId); setSelectedId(updated.id);
    }, "计划修改已保存，新版本需要重新审批");
  }

  async function decide(decision: "approve" | "reject") {
    if (!selectedPlan) return;
    await act(async () => {
      await api<Plan>(`/organizations/${orgId}/plans/${selectedPlan.id}/decision`, {
        method: "POST",
        body: JSON.stringify({ decision, expected_content_hash: selectedPlan.content_hash, comment: comment || null }),
      });
      await refresh(orgId);
    }, decision === "approve" ? "计划已批准，可以正式生成任务" : "计划已拒绝");
  }

  async function apply() {
    if (!selectedPlan) return;
    await act(async () => {
      await api(`/organizations/${orgId}/plans/${selectedPlan.id}/apply`, { method: "POST", body: "{}" });
      await refresh(orgId);
    }, "计划已落成正式任务，任务仍处于待规划状态");
  }

  function updateTask(index: number, patch: Partial<PlanTask>) {
    setDraft((current) => current ? ({ ...current, tasks: current.tasks.map((task, i) => i === index ? { ...task, ...patch } : task) }) : current);
  }

  if (loading) return <main className="loading">正在加载计划工作台…</main>;

  return (
    <WorkbenchShell activePath="/planning">
    <main className="content" style={{ maxWidth: 1120, minHeight: "100vh" }}>
      <div className="section-title">
        <div><div className="eyebrow">GOAL → PLAN → APPROVAL → TASKS</div><h1>AI 计划与审批</h1><p>AI 负责提出方案，人负责判断与授权，系统负责可靠落地。</p></div>
        <Link className="text-button" href="/">← 返回公司控制台</Link>
      </div>
      {error && <div className="alert error">{error}<button onClick={() => setError("")}>×</button></div>}
      {notice && <div className="alert success">{notice}<button onClick={() => setNotice("")}>×</button></div>}
      <section className="panel-card">
        <div className="panel-heading"><div><h2>生成经营计划</h2><p>基于目标、成功指标和当前组织岗位生成任务建议</p></div>
          <select aria-label="选择公司" value={orgId} onChange={(e) => { setOrgId(e.target.value); setSelectedId(""); setGoalId(""); }} className="field-input">{organizations.map((org) => <option key={org.id} value={org.id}>{org.name}</option>)}</select>
        </div>
        <form onSubmit={generate} className="stack-form">
          <label className="field"><span>选择经营目标</span><select required value={goalId} onChange={(e) => setGoalId(e.target.value)}><option value="">选择一个目标…</option>{goals.map((goal) => <option key={goal.id} value={goal.id}>{goal.title}</option>)}</select></label>
          <label className="field"><span>补充背景与约束（可选）</span><textarea rows={3} value={context} onChange={(e) => setContext(e.target.value)} placeholder="例如：团队只有 2 名工程师；先完成最小可用版本；预算需控制在…" /></label>
          <button className="primary-button" disabled={busy || !goalId}>{busy ? "正在生成…" : "✳ 生成 AI 计划"}</button>
          {!goals.length && <div className="empty-state">当前公司还没有经营目标，请先回到公司控制台创建目标。</div>}
        </form>
      </section>

      <div className="planning-layout">
        <section className="panel-card plan-inbox">
          <div className="panel-heading"><div><h2>计划提案</h2><p>{plans.length} 份提案</p></div><button className="text-button" onClick={() => refresh(orgId)}>刷新</button></div>
          {plans.length ? plans.map((plan) => <button key={plan.id} className={plan.id === selectedId ? "proposal-item selected" : "proposal-item"} onClick={() => setSelectedId(plan.id)}>
            <strong>{plan.title}</strong><span>{plan.status === "pending_approval" ? "待审批" : plan.status === "approved" ? "已批准" : plan.status === "rejected" ? "已拒绝" : "已落地"}</span><small>{plan.tasks.length} 个任务 · {plan.provider} / {plan.model}</small>
          </button>) : <div className="empty-state">还没有计划提案。</div>}
        </section>

        <section className="panel-card plan-detail">
          {selectedPlan && draft ? <>
            <div className="panel-heading"><div><div className="eyebrow">PLAN REVIEW</div><h2>{selectedPlan.title}</h2><p>状态：{selectedPlan.status} · 内容指纹 {selectedPlan.content_hash.slice(0, 12)}…</p></div><span className={`pill ${selectedPlan.status === "approved" ? "done" : selectedPlan.status === "pending_approval" ? "review" : "neutral"}`}>{selectedPlan.status}</span></div>
            <label className="field"><span>计划标题</span><input value={draft.title} disabled={selectedPlan.status !== "pending_approval"} onChange={(e) => setDraft({ ...draft, title: e.target.value })} /></label>
            <label className="field"><span>目标理解</span><textarea rows={3} value={draft.goal_interpretation} disabled={selectedPlan.status !== "pending_approval"} onChange={(e) => setDraft({ ...draft, goal_interpretation: e.target.value })} /></label>
            <label className="field"><span>计划摘要</span><textarea rows={3} value={draft.summary} disabled={selectedPlan.status !== "pending_approval"} onChange={(e) => setDraft({ ...draft, summary: e.target.value })} /></label>
            <div className="review-block"><h3>任务分解与岗位分配</h3><p>修改任何内容都会生成新哈希，之前的审批不能复用。</p>
              {draft.tasks.map((task, index) => <article className="draft-task" key={index}>
                <div className="draft-task-head"><strong>{index + 1}. {task.title}</strong><span className="pill neutral">{task.depends_on.length ? `依赖 ${task.depends_on.map((d) => d + 1).join(", ")}` : "无前置依赖"}</span></div>
                <label className="field"><span>任务名称</span><input value={task.title} disabled={selectedPlan.status !== "pending_approval"} onChange={(e) => updateTask(index, { title: e.target.value })} /></label>
                <label className="field"><span>任务说明</span><textarea rows={2} value={task.description} disabled={selectedPlan.status !== "pending_approval"} onChange={(e) => updateTask(index, { description: e.target.value })} /></label>
                <label className="field"><span>建议负责岗位</span><select value={task.owner_role_code || ""} disabled={selectedPlan.status !== "pending_approval"} onChange={(e) => updateTask(index, { owner_role_code: e.target.value || null })}><option value="">暂不分配</option>{roleOptions.map((role) => <option key={role.code} value={role.code}>{role.label}</option>)}</select></label>
                <label className="field"><span>验收标准（每行一项）</span><textarea rows={2} value={task.acceptance_criteria.join("\n")} disabled={selectedPlan.status !== "pending_approval"} onChange={(e) => updateTask(index, { acceptance_criteria: e.target.value.split("\n").map((line) => line.trim()).filter(Boolean) })} /></label>
              </article>)}
            </div>
            <div className="review-block"><h3>前提假设</h3><p>{selectedPlan.assumptions.length ? selectedPlan.assumptions.join("；") : "无"}</p><h3>风险提示</h3><p>{selectedPlan.risks.length ? selectedPlan.risks.join("；") : "无"}</p></div>
            {selectedPlan.status === "pending_approval" && <>
              <label className="field"><span>审批意见</span><textarea rows={2} value={comment} onChange={(e) => setComment(e.target.value)} placeholder="可选：记录审批依据、修改要求或拒绝原因" /></label>
              <div className="approval-actions"><button className="secondary-button" disabled={busy} onClick={saveRevision}>保存修改</button><button className="danger-button" disabled={busy} onClick={() => decide("reject")}>拒绝计划</button><button className="primary-button" disabled={busy} onClick={() => decide("approve")}>批准此版本</button></div>
            </>}
            {selectedPlan.status === "approved" && <div className="approval-actions"><button className="primary-button" disabled={busy} onClick={apply}>批准已完成，生成正式任务</button></div>}
            {selectedPlan.status === "applied" && <div className="alert success">已生成 {selectedPlan.applied_task_ids.length} 个任务。它们尚未启动执行。</div>}
            <div className="hash-note">审批绑定 SHA-256：{selectedPlan.content_hash}</div>
          </> : <div className="empty-state">选择一份计划提案，或先为经营目标生成新计划。</div>}
        </section>
      </div>
      <footer className="footer-note">OrgOS Phase 2 · 计划生成不等于任务执行 · 正式任务创建必须经过人工审批</footer>
      <style jsx>{`
        .planning-layout{display:grid;grid-template-columns:280px minmax(0,1fr);gap:15px;align-items:start}
        .plan-inbox{position:sticky;top:15px}
        .plan-detail{min-width:0}
        .proposal-item{display:grid;gap:6px;width:100%;text-align:left;background:#fff;border:1px solid #e7ebe7;border-radius:8px;padding:12px;margin:8px 0}
        .proposal-item.selected{border-color:#6e9e7b;background:#f4f8f4}
        .proposal-item strong{font-size:11px;color:#24372c}
        .proposal-item span,.proposal-item small{font-size:9px;color:#78867d}
        .review-block{border-top:1px solid #e7ebe7;margin-top:18px;padding-top:16px}
        .review-block h3{font-size:12px;margin:0 0 6px}
        .review-block p{font-size:10px;color:#78867d;line-height:1.6;margin:0 0 12px}
        .draft-task{border:1px solid #e7ebe7;border-radius:9px;padding:14px;margin:12px 0;display:grid;gap:10px}
        .draft-task-head{display:flex;justify-content:space-between;align-items:center;gap:8px}
        .draft-task-head strong{font-size:11px}
        .approval-actions{display:flex;justify-content:flex-end;gap:8px;flex-wrap:wrap;margin-top:17px}
        .secondary-button,.danger-button{border:1px solid #dfe7df;background:white;color:#52665a;border-radius:7px;padding:10px 13px;font-size:10px}
        .danger-button{color:#a64b45;border-color:#ecd8d5}
        .hash-note{font-size:9px;color:#929e96;overflow-wrap:anywhere;border-top:1px solid #edf0ed;padding-top:12px;margin-top:15px}
        .field-input{border:1px solid #dfe6df;background:white;border-radius:7px;padding:8px;font-size:10px}
        @media(max-width:850px){.planning-layout{grid-template-columns:1fr}.plan-inbox{position:static}}
      `}</style>
    </main>
    </WorkbenchShell>
  );
}
