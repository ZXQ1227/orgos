"use client";

import { apiFetch } from "../../lib/api";
import { WorkbenchShell } from "../../components/workbench-shell";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

type Org = { id: string; name: string };
type Role = { id: string; name: string };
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
};
type Run = { id: string; task_id: string; agent_id: string; status: string; created_at?: string | null; attempt_count?: number };
type TimelineEvent = { id: string; type: string; event: string; occurred_at: string; actor_type?: string; actor_id?: string; status?: string; reference_id?: string | null; from_status?: string | null; to_status?: string | null; tool_code?: string; attempt?: number; episode?: number; evidence_hash?: string | null; error_code?: string | null; title?: string | null };
type TimelinePage = { items: TimelineEvent[]; limit: number; offset: number; has_more: boolean };
const timelineTypes = ["all", "audit", "dispatch", "run", "run_event", "tool_call", "recovery", "recovery_event", "deliverable"] as const;
const timelineLabels: Record<string, string> = { audit: "任务状态", dispatch: "分派", run: "Agent 执行", run_event: "运行事件", tool_call: "工具调用", recovery: "异常恢复", recovery_event: "恢复事件", deliverable: "交付物" };
const timelineEventLabels: Record<string, string> = { "task.created": "任务创建", "task.status_changed": "任务状态变更", "deliverable.created": "提交交付物" };

const statusMeta: Record<string, { label: string; hint: string; tone: string }> = {
  backlog: { label: "待分派", hint: "任务尚未分派 Agent，需要先完成候选评估与人工确认。", tone: "neutral" },
  ready: { label: "待执行", hint: "任务已分派，可以进入执行控制台创建运行。", tone: "ready" },
  running: { label: "执行中", hint: "Agent 正在处理任务，可在执行控制台查看事件与工具调用。", tone: "running" },
  review: { label: "待验收", hint: "已有执行结果等待人工验收。", tone: "review" },
  blocked: { label: "受阻", hint: "任务当前受阻，排除阻塞后可重新放回待执行。", tone: "blocked" },
  done: { label: "已完成", hint: "任务已通过验收。", tone: "done" },
  failed: { label: "执行失败", hint: "最近一次执行失败，可在执行控制台检查原因并决定是否重试。", tone: "failed" },
  cancelled: { label: "已取消", hint: "任务已取消，保留历史执行记录。", tone: "neutral" },
};
const riskLabels: Record<string, string> = { low: "低风险", medium: "中风险", high: "高风险", critical: "关键风险" };
const filters = ["all", "backlog", "ready", "running", "review", "blocked", "failed", "done"] as const;
type Filter = typeof filters[number];

async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await apiFetch(`/api/orgos/api/v1${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers || {}) },
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body.detail || `请求失败 (${response.status})`);
  return body as T;
}

export default function TaskWorkspace() {
  const requestSequence = useRef(0);
  const timelineSequence = useRef(0);
  const [organizations, setOrganizations] = useState<Org[]>([]);
  const [orgId, setOrgId] = useState("");
  const [tasks, setTasks] = useState<Task[]>([]);
  const [roles, setRoles] = useState<Role[]>([]);
  const [agents, setAgents] = useState<Agent[]>([]);
  const [runs, setRuns] = useState<Run[]>([]);
  const [selectedId, setSelectedId] = useState("");
  const [filter, setFilter] = useState<Filter>("all");
  const [query, setQuery] = useState("");
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const initialStatus = params.get("status") as Filter | null;
    if (initialStatus && filters.includes(initialStatus)) setFilter(initialStatus);
    setQuery(params.get("q") || "");
    setSelectedId(params.get("selected") || "");
  }, []);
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

  const refresh = useCallback(async (organizationId: string) => {
    if (!organizationId) return;
    const sequence = ++requestSequence.current;
    const root = `/organizations/${organizationId}`;
    const [nextTasks, nextRoles, nextAgents, nextRuns] = await Promise.all([
      api<Task[]>(`${root}/tasks`),
      api<Role[]>(`${root}/roles`),
      api<Agent[]>(`${root}/agents`),
      api<Run[]>(`${root}/execution-runs?limit=200`),
    ]);
    if (sequence !== requestSequence.current) return;
    setTasks(nextTasks);
    setRoles(nextRoles);
    setAgents(nextAgents);
    setRuns(nextRuns);
    setSelectedId((current) => current && nextTasks.some((task) => task.id === current) ? current : (nextTasks[0]?.id || ""));
  }, []);

  useEffect(() => {
    let active = true;
    api<Org[]>("/organizations")
      .then((items) => {
        if (!active) return;
        setOrganizations(items);
        const requestedOrgId = new URLSearchParams(window.location.search).get("orgId");
        setOrgId(items.find((org) => org.id === requestedOrgId)?.id || items[0]?.id || "");
      })
      .catch((cause: Error) => { if (active) setError(cause.message); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    if (!orgId) return;
    setTasks([]);
    setRoles([]);
    setAgents([]);
    setRuns([]);
    setSelectedId("");
    setLoading(true);
    let active = true;
    refresh(orgId)
      .catch((cause: Error) => { if (active) setError(cause.message); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [orgId, refresh]);

  const roleMap = useMemo(() => new Map(roles.map((role) => [role.id, role.name])), [roles]);
  const agentMap = useMemo(() => new Map(agents.map((agent) => [agent.id, agent.display_name])), [agents]);
  const visibleTasks = useMemo(() => {
    const normalized = query.trim().toLocaleLowerCase();
    return tasks.filter((task) => {
      const matchesStatus = filter === "all" || task.status === filter;
      const matchesQuery = !normalized || [task.title, task.description || "", agentMap.get(task.owner_agent_id || "") || "", roleMap.get(task.owner_role_id || "") || ""]
        .some((value) => value.toLocaleLowerCase().includes(normalized));
      return matchesStatus && matchesQuery;
    });
  }, [tasks, filter, query, agentMap, roleMap]);
  const selectedTask = tasks.find((task) => task.id === selectedId) || null;
  const selectedRun = selectedTask ? runs.filter((run) => run.task_id === selectedTask.id).sort((a, b) => (Date.parse(b.created_at || "") || 0) - (Date.parse(a.created_at || "") || 0))[0] || null : null;
  useEffect(() => {
    if (!orgId || !selectedTask) { setTimeline([]); setTimelineHasMore(false); return; }
    const sequence = ++timelineSequence.current;
    let active = true;
    setTimeline([]); setTimelineHasMore(false); setTimelineLoadingMore(false);
    setTimelineLoading(true); setTimelineError("");
    api<TimelinePage>(`/organizations/${orgId}/tasks/${selectedTask.id}/timeline?limit=50&offset=0`)
      .then(page => { if (active && sequence === timelineSequence.current) { setTimeline(page.items); setTimelineHasMore(page.has_more); } })
      .catch(cause => { if (active && sequence === timelineSequence.current) setTimelineError(cause instanceof Error ? cause.message : "加载任务证据时间线失败"); })
      .finally(() => { if (active && sequence === timelineSequence.current) setTimelineLoading(false); });
    return () => { active = false; timelineSequence.current += 1; };
  }, [orgId, selectedTask?.id, tasks, runs]);

  async function loadMoreTimeline() {
    if (!orgId || !selectedTask || timelineLoadingMore || !timelineHasMore) return;
    setTimelineLoadingMore(true);
    const sequence = timelineSequence.current;
    try {
      const page = await api<TimelinePage>(`/organizations/${orgId}/tasks/${selectedTask.id}/timeline?limit=50&offset=${timeline.length}`);
      if (sequence !== timelineSequence.current) return;
      setTimeline(current => [...current, ...page.items]);
      setTimelineHasMore(page.has_more);
    } catch (cause) {
      if (sequence === timelineSequence.current) setTimelineError(cause instanceof Error ? cause.message : "加载更多任务事件失败");
    } finally {
      if (sequence === timelineSequence.current) setTimelineLoadingMore(false);
    }
  }
  const handoffQuery = selectedTask ? new URLSearchParams({ orgId, taskId: selectedTask.id, returnTo: `/tasks?orgId=${encodeURIComponent(orgId)}&status=${filter}&q=${encodeURIComponent(query)}&selected=${encodeURIComponent(selectedTask.id)}` }).toString() : "";
  const counts = useMemo(() => Object.fromEntries(filters.map((key) => [key, key === "all" ? tasks.length : tasks.filter((task) => task.status === key).length])) as Record<Filter, number>, [tasks]);

  async function transition(targetStatus: string) {
    if (!selectedTask) return;
    setBusy(true); setError(""); setNotice("");
    try {
      await api(`/organizations/${orgId}/tasks/${selectedTask.id}/transitions`, {
        method: "POST",
        body: JSON.stringify({ target_status: targetStatus, expected_status: selectedTask.status }),
      });
      await refresh(orgId);
      setNotice(targetStatus === "done" ? "任务已验收完成" : targetStatus === "ready" ? "任务已重新放回待执行" : "任务状态已更新");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "任务状态更新失败");
    } finally {
      setBusy(false);
    }
  }

  if (loading) return <main className="loading">正在加载任务工作台…</main>;
  if (!organizations.length) return <main className="onboarding"><h1>请先创建公司</h1><Link href="/">返回 OrgOS</Link></main>;

  return (
    <WorkbenchShell activePath="/tasks" workspaceSwitcher={
      <div className="company-switcher">
        <span className="company-avatar">{organizations.find((org) => org.id === orgId)?.name.slice(0, 1)}</span>
        <span className="company-name">{organizations.find((org) => org.id === orgId)?.name}</span>
        <select aria-label="切换公司" value={orgId} onChange={(event) => setOrgId(event.target.value)}>
          {organizations.map((org) => <option key={org.id} value={org.id}>{org.name}</option>)}
        </select>
      </div>
    }>
      <main className="content task-workspace">
        <div className="section-title">
          <div><div className="eyebrow">TASK LIFECYCLE WORKSPACE</div><h1>任务工作台</h1><p>从任务分派、Agent 执行到交付验收，沿着同一条任务记录跟踪全生命周期。</p></div>
          <div className="task-workspace-actions"><Link className="secondary-button" href={selectedTask ? `/dispatch?${handoffQuery}` : "/dispatch"}>打开任务调度</Link><Link className="primary-button" href={selectedTask ? `/execution?${handoffQuery}` : "/execution"}>打开执行控制台</Link></div>
        </div>
        {error && <div className="alert error">{error}<button onClick={() => setError("")}>×</button></div>}
        {notice && <div className="alert success">{notice}<button onClick={() => setNotice("")}>×</button></div>}
        <div className="metric-grid task-lifecycle-metrics">
          <div className="metric-card"><span>全部任务</span><strong>{tasks.length}</strong><small>当前组织任务总量</small></div>
          <div className="metric-card"><span>待分派</span><strong>{counts.backlog}</strong><small>等待人工分派 Agent</small></div>
          <div className="metric-card"><span>执行中</span><strong>{counts.running}</strong><small>正在运行的任务</small></div>
          <div className="metric-card"><span>待验收</span><strong>{counts.review}</strong><small>等待人工确认交付</small></div>
        </div>
        <div className="task-workspace-layout">
          <section className="panel-card task-inbox">
            <div className="panel-heading"><div><h2>任务列表</h2><p>{visibleTasks.length} / {tasks.length} 项</p></div><button className="text-button" onClick={() => refresh(orgId)}>↻ 刷新</button></div>
            <label className="field"><span>搜索任务</span><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="任务名称、描述、负责人或岗位" /></label>
            <div className="task-filter-list">
              {filters.map((key) => <button key={key} className={filter === key ? "active" : ""} onClick={() => setFilter(key)}><span>{key === "all" ? "全部" : statusMeta[key]?.label || key}</span><b>{counts[key]}</b></button>)}
            </div>
            <div className="task-inbox-list">
              {visibleTasks.map((task) => <button key={task.id} className={selectedId === task.id ? "task-inbox-item selected" : "task-inbox-item"} onClick={() => setSelectedId(task.id)}>
                <span className={`status-dot ${task.status}`} />
                <span className="task-inbox-copy"><strong>{task.title}</strong><small>{agentMap.get(task.owner_agent_id || "") || roleMap.get(task.owner_role_id || "") || "尚未分配负责人"}</small></span>
                <span className={`pill ${statusMeta[task.status]?.tone || "neutral"}`}>{statusMeta[task.status]?.label || task.status}</span>
              </button>)}
              {!visibleTasks.length && <div className="empty-state">没有符合条件的任务。试试其他筛选条件，或到任务调度创建任务。</div>}
            </div>
          </section>
          <section className="panel-card task-detail">
            {selectedTask ? <>
              <div className="panel-heading task-detail-heading">
                <div><div className="eyebrow">TASK DETAIL</div><h2>{selectedTask.title}</h2><p>{selectedTask.id}</p></div>
                <span className={`pill ${statusMeta[selectedTask.status]?.tone || "neutral"}`}>{statusMeta[selectedTask.status]?.label || selectedTask.status}</span>
              </div>
              <p className="task-detail-description">{selectedTask.description || "暂无任务说明"}</p>
              <div className="task-facts">
                <div><small>负责人 Agent</small><strong>{agentMap.get(selectedTask.owner_agent_id || "") || "尚未分配"}</strong></div>
                <div><small>责任岗位</small><strong>{roleMap.get(selectedTask.owner_role_id || "") || "未限定岗位"}</strong></div>
                <div><small>风险等级</small><strong>{riskLabels[selectedTask.risk_level] || selectedTask.risk_level}</strong></div>
                <div><small>执行记录</small><strong>{selectedRun ? statusMeta[selectedRun.status]?.label || selectedRun.status : "尚无运行记录"}</strong></div>
              </div>
              <section className="task-detail-section"><h3>能力要求</h3>
                <div className="task-requirement-list">{(selectedTask.required_capabilities || []).length ? selectedTask.required_capabilities.map((item) => <span key={item.code}>{item.code} · ≥{item.min_proficiency}/5</span>) : <span className="muted">未指定任务级能力要求</span>}</div>
              </section>
              <section className="task-detail-section"><h3>验收标准</h3>
                {(selectedTask.acceptance_criteria || []).length ? <ul>{selectedTask.acceptance_criteria.map((criterion, index) => <li key={index}>{criterion}</li>)}</ul> : <p className="muted">尚未定义验收标准</p>}
              </section>
              <div className="task-next-step">
                <strong>当前阶段建议</strong>
                <p>{statusMeta[selectedTask.status]?.hint || "请查看任务状态并选择下一步操作。"}</p>
                <div className="task-next-actions">
                  {selectedTask.status === "backlog" && <Link className="primary-button" href={selectedTask ? `/dispatch?${handoffQuery}` : "/dispatch"}>前往生成分派建议</Link>}
                  {selectedTask.status === "ready" && <Link className="primary-button" href={selectedTask ? `/execution?${handoffQuery}` : "/execution"}>前往创建执行</Link>}
                  {(selectedTask.status === "running" || selectedTask.status === "failed") && <Link className="primary-button" href={selectedTask ? `/execution?${handoffQuery}` : "/execution"}>查看执行记录</Link>}
                  {selectedTask.status === "review" && <><button className="primary-button" disabled={busy} onClick={() => transition("done")}>验收通过</button><button className="secondary-button" disabled={busy} onClick={() => transition("ready")}>退回待执行</button></>}
                  {selectedTask.status === "blocked" && <button className="primary-button" disabled={busy} onClick={() => transition("ready")}>解除阻塞并重新排队</button>}
                  {selectedTask.status === "done" && <span className="pill done">已完成交付</span>}
                  {selectedTask.status === "cancelled" && <span className="muted">任务已取消，不提供快捷状态变更。</span>}
                  {!selectedTask.owner_agent_id && selectedTask.status !== "backlog" && <Link className="text-button" href={selectedTask ? `/dispatch?${handoffQuery}` : "/dispatch"}>查看调度工作台 →</Link>}
                </div>
              </div>
              {selectedRun && <div className="task-run-reference"><span>最近执行记录</span><strong>{selectedRun.id}</strong><small>{selectedRun.created_at ? new Date(selectedRun.created_at).toLocaleString() : "时间信息不可用"} · 尝试 {selectedRun.attempt_count ?? "未知"}</small></div>}
              <section className="task-detail-section task-timeline"><div className="timeline-heading"><h3>生命周期与证据</h3><span>{timeline.length} 条已加载</span></div>
                <div className="timeline-filters">{timelineTypes.map(type => <button key={type} className={timelineFilter === type ? "active" : ""} onClick={() => setTimelineFilter(type)}>{type === "all" ? "全部" : timelineLabels[type]}</button>)}</div>
                {timelineLoading ? <p className="muted">正在加载任务事件…</p> : timelineError && !timeline.length ? <p className="timeline-error">{timelineError}</p> : timeline.length ? <><ol>{timeline.filter(item => timelineFilter === "all" || item.type === timelineFilter).map(item => <li key={`${item.type}:${item.id}`}><span className={`timeline-marker ${item.type}`} /><div className="timeline-copy"><strong>{timelineEventLabels[item.event] || item.event}</strong><small>{new Date(item.occurred_at).toLocaleString()} · {item.actor_type || "system"}{item.actor_id ? ` / ${item.actor_id}` : ""}</small>{(item.from_status || item.to_status) && <small>{item.from_status || "初始"} → {item.to_status || "未知"}</small>}{item.title && <small>交付物：{item.title}</small>}{item.tool_code && <small>工具：{item.tool_code}</small>}{item.error_code && <small>错误代码：{item.error_code}</small>}{item.attempt !== undefined && <small>执行尝试：{item.attempt}</small>}{item.episode !== undefined && <small>恢复轮次：{item.episode}</small>}{item.evidence_hash && <code title={item.evidence_hash}>SHA-256 · {item.evidence_hash.slice(0, 16)}…</code>}{item.reference_id && <small>关联记录：{item.reference_id}</small>}</div><span className="timeline-type">{timelineLabels[item.type] || item.type}</span></li>)}</ol>{timelineHasMore && <button className="secondary-button timeline-more" disabled={timelineLoadingMore} onClick={loadMoreTimeline}>{timelineLoadingMore ? "正在加载…" : "加载更多事件"}</button>}{timelineError && <p className="timeline-error">{timelineError}</p>}</> : <p className="muted">暂无生命周期事件。任务创建、分派、运行与交付记录会在这里汇总。</p>}
              </section>
            </> : <div className="empty-state">选择一项任务，查看它的负责人、能力要求、执行记录和下一步操作。</div>}
          </section>
        </div>
        <footer className="footer-note">任务状态与执行记录来自服务端；分派、运行审批、工具授权和执行治理仍由各自的服务端策略控制。</footer>
      </main>
      <style jsx>{`
        .task-workspace-actions,.task-next-actions{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
        .task-workspace-layout{display:grid;grid-template-columns:minmax(290px, .85fr) minmax(0,1.4fr);gap:14px;align-items:start}
        .task-inbox,.task-detail{min-width:0}
        .task-timeline ol{list-style:none;padding:0;margin:10px 0 0;display:grid;gap:0}
        .timeline-heading{display:flex;align-items:center;justify-content:space-between}
        .timeline-heading span,.timeline-type{font-size:9px;color:#87938a}
        .timeline-filters{display:flex;gap:5px;flex-wrap:wrap;margin:10px 0}
        .timeline-filters button{border:1px solid #e5eae5;border-radius:6px;background:#fff;color:#68776c;padding:5px 7px;font-size:9px}
        .timeline-filters button.active{border-color:#9bb8a1;background:#f1f7f2;color:#2e5b3b}
        .timeline-more{margin-top:10px}
        .task-timeline li{position:relative;display:flex;gap:10px;padding:10px 0;border-bottom:1px solid #edf0ed;align-items:flex-start}
        .timeline-marker{width:8px;height:8px;border-radius:50%;background:#91a99a;margin-top:4px;flex:none}
        .timeline-copy{display:grid;gap:4px;min-width:0;flex:1}
        .timeline-copy strong{font-size:10px;color:#34473a;overflow-wrap:anywhere}
        .timeline-copy small,.timeline-copy code{font-size:9px;color:#87938a;overflow-wrap:anywhere}
        .timeline-error{font-size:10px;color:#a34b42}
        .task-inbox{position:sticky;top:14px}
        .task-filter-list{display:flex;flex-wrap:wrap;gap:6px;margin:12px 0}
        .task-filter-list button{display:flex;gap:8px;align-items:center;border:1px solid #e5eae5;border-radius:7px;background:#fff;color:#68776c;padding:7px 9px;font-size:10px}
        .task-filter-list button.active{border-color:#9bb8a1;background:#f1f7f2;color:#2e5b3b}
        .task-filter-list b{font-variant-numeric:tabular-nums}
        .task-inbox-list{display:grid;gap:6px;max-height:680px;overflow:auto}
        .task-inbox-item{width:100%;display:flex;align-items:center;gap:9px;text-align:left;border:1px solid #edf0ed;border-radius:8px;background:#fff;padding:10px}
        .task-inbox-item.selected{border-color:#8eae96;background:#f5f9f5}
        .task-inbox-copy{display:grid;gap:4px;min-width:0;flex:1}
        .task-inbox-copy strong{font-size:11px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:#2b3c30}
        .task-inbox-copy small{font-size:9px;color:#7a887e}
        .task-detail-heading h2{margin:4px 0;font-size:18px}
        .task-detail-heading p{margin:0;color:#849087;font-size:9px;overflow-wrap:anywhere}
        .task-detail-description{font-size:11px;color:#627167;line-height:1.7;margin:15px 0}
        .task-facts{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px}
        .task-facts>div{background:#f7f9f7;border:1px solid #edf0ed;border-radius:8px;padding:10px;display:grid;gap:5px;min-width:0}
        .task-facts small,.task-run-reference span{font-size:9px;color:#87938a}
        .task-facts strong{font-size:11px;color:#304136;overflow-wrap:anywhere}
        .task-detail-section{border-top:1px solid #edf0ed;margin-top:17px;padding-top:14px}
        .task-detail-section h3,.task-next-step>strong{font-size:12px;margin:0 0 9px;color:#34473a}
        .task-requirement-list{display:flex;gap:6px;flex-wrap:wrap}
        .task-requirement-list span{font-size:9px;background:#f1f5f1;color:#596b5e;border-radius:5px;padding:5px 7px}
        .task-detail-section ul{padding-left:18px;margin:0;display:grid;gap:7px;color:#59685e;font-size:10px;line-height:1.6}
        .task-next-step{border:1px solid #e5ece5;background:#f8faf8;border-radius:9px;padding:13px;margin-top:17px}
        .task-next-step p{font-size:10px;color:#6d7b71;line-height:1.6;margin:0 0 11px}
        .task-run-reference{display:grid;gap:4px;border-top:1px solid #edf0ed;margin-top:16px;padding-top:13px}
        .task-run-reference strong{font-size:10px;overflow-wrap:anywhere}
        .task-run-reference small{font-size:9px;color:#7b887e}
        .task-workspace :global(.secondary-button){border:1px solid #dfe7df;background:white;color:#52665a;border-radius:7px;padding:10px 13px;font-size:10px;text-decoration:none}
        .task-workspace :global(.primary-button){display:inline-flex;align-items:center;text-decoration:none}
        @media(max-width:900px){.task-workspace-layout{grid-template-columns:1fr}.task-inbox{position:static}.task-facts{grid-template-columns:repeat(2,minmax(0,1fr))}}
        @media(max-width:520px){.task-facts{grid-template-columns:1fr 1fr}.task-workspace-actions{width:100%}}
      `}</style>
    </WorkbenchShell>
  );
}
