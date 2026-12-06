"use client";

import { apiFetch } from "../../lib/api";
import { WorkbenchShell } from "../../components/workbench-shell";
import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";

type Org = { id: string; name: string };
type InboxItem = {
  id: string;
  kind: string;
  category: string;
  priority: "critical" | "high" | "normal" | "low";
  title: string;
  description: string;
  occurred_at: string;
  status?: string | null;
  task_id?: string | null;
  run_id?: string | null;
  reference_id?: string | null;
  href: string;
  action_label: string;
};
type InboxSummary = {
  total: number;
  critical: number;
  high: number;
  normal: number;
  low: number;
  by_category: Record<string, number>;
  is_complete: boolean;
  truncated_sources: string[];
};
type InboxPage = {
  items: InboxItem[];
  summary: InboxSummary;
  total: number;
  limit: number;
  offset: number;
  has_more: boolean;
};

const categories = [
  { id: "all", label: "全部事项" },
  { id: "approval", label: "审批" },
  { id: "dispatch", label: "分派" },
  { id: "task", label: "任务异常" },
  { id: "execution", label: "执行异常" },
  { id: "recovery", label: "异常恢复" },
  { id: "cost", label: "成本" },
] as const;
const priorities = [
  { id: "all", label: "全部优先级" },
  { id: "critical", label: "紧急" },
  { id: "high", label: "高" },
  { id: "normal", label: "普通" },
  { id: "low", label: "低" },
] as const;
const categoryLabels: Record<string, string> = {
  approval: "审批", dispatch: "分派", task: "任务异常",
  execution: "执行异常", recovery: "异常恢复", cost: "成本",
};
const priorityLabels: Record<string, string> = {
  critical: "紧急", high: "高优先级", normal: "普通", low: "低优先级",
};
const kindLabels: Record<string, string> = {
  plan_approval: "计划审批", dispatch_approval: "分派确认",
  unassigned_task: "待分派任务", blocked_task: "阻塞任务",
  failed_task: "失败任务", review_task: "交付待验收", execution_approval: "执行审批",
  failed_run: "失败执行", tool_approval: "工具审批",
  recovery_required: "待核实恢复", unpriced_usage: "待计价成本",
};

async function api<T>(path: string): Promise<T> {
  const response = await apiFetch(`/api/orgos/api/v1${path}`, { cache: "no-store" });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body.detail || `请求失败 (${response.status})`);
  return body as T;
}

function date(value: string) {
  return new Date(value).toLocaleString();
}

export default function OperationsInboxPage() {
  const sequence = useRef(0);
  const [organizations, setOrganizations] = useState<Org[]>([]);
  const [orgId, setOrgId] = useState("");
  const [items, setItems] = useState<InboxItem[]>([]);
  const [summary, setSummary] = useState<InboxSummary | null>(null);
  const [category, setCategory] = useState<(typeof categories)[number]["id"]>("all");
  const [priority, setPriority] = useState<(typeof priorities)[number]["id"]>("all");
  const [hasMore, setHasMore] = useState(false);
  const [filteredTotal, setFilteredTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    api<Org[]>("/organizations")
      .then((orgs) => {
        if (!active) return;
        setOrganizations(orgs);
        const requested = new URLSearchParams(window.location.search).get("orgId");
        setOrgId(orgs.find((org) => org.id === requested)?.id || orgs[0]?.id || "");
      })
      .catch((cause) => { if (active) setError(cause instanceof Error ? cause.message : "组织加载失败"); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, []);

  const loadInbox = useCallback(async (organizationId: string, nextCategory: string, nextPriority: string) => {
    if (!organizationId) return;
    const requestId = ++sequence.current;
    setLoading(true);
    setError("");
    setItems([]);
    setHasMore(false);
    setFilteredTotal(0);
    try {
      const params = new URLSearchParams({ limit: "50", offset: "0" });
      if (nextCategory !== "all") params.set("category", nextCategory);
      if (nextPriority !== "all") params.set("priority", nextPriority);
      const page = await api<InboxPage>(`/organizations/${organizationId}/operations/inbox?${params}`);
      if (requestId !== sequence.current) return;
      setItems(page.items);
      setFilteredTotal(page.total);
      setSummary(page.summary);
      setHasMore(page.has_more);
    } catch (cause) {
      if (requestId === sequence.current) setError(cause instanceof Error ? cause.message : "运营待办加载失败");
    } finally {
      if (requestId === sequence.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (orgId) void loadInbox(orgId, category, priority);
    return () => { sequence.current += 1; };
  }, [orgId, category, priority, loadInbox]);

  async function loadMore() {
    if (!orgId || loadingMore || !hasMore) return;
    const requestId = sequence.current;
    setLoadingMore(true);
    try {
      const params = new URLSearchParams({ limit: "50", offset: String(items.length) });
      if (category !== "all") params.set("category", category);
      if (priority !== "all") params.set("priority", priority);
      const page = await api<InboxPage>(`/organizations/${orgId}/operations/inbox?${params}`);
      if (requestId !== sequence.current) return;
      setItems((current) => [...current, ...page.items]);
      setHasMore(page.has_more);
    } catch (cause) {
      if (requestId === sequence.current) setError(cause instanceof Error ? cause.message : "加载更多待办失败");
    } finally {
      if (requestId === sequence.current) setLoadingMore(false);
    }
  }

  const currentOrg = organizations.find((org) => org.id === orgId);
  if (loading && !organizations.length) return <main className="loading">正在加载运营待办…</main>;
  if (!organizations.length) return <main className="onboarding"><h1>请先创建公司</h1><Link href="/">返回 OrgOS</Link></main>;

  return (
    <WorkbenchShell activePath="/operations" workspaceSwitcher={
      <label className="company-switcher">
        <span className="company-avatar">{currentOrg?.name.slice(0, 1) || "O"}</span>
        <span className="company-name">{currentOrg?.name || "选择组织"}</span>
        <select aria-label="切换组织" value={orgId} onChange={(event) => setOrgId(event.target.value)}>
          {organizations.map((org) => <option key={org.id} value={org.id}>{org.name}</option>)}
        </select>
      </label>
    }>
      <main className="operations-page">
        <section className="operations-heading">
          <div>
            <div className="eyebrow">OPERATIONS / ATTENTION QUEUE</div>
            <h1>运营待办</h1>
            <p>把审批、任务异常、执行故障、恢复和成本问题集中到一个入口。</p>
          </div>
          <button className="refresh-button" onClick={() => void loadInbox(orgId, category, priority)}>刷新队列</button>
        </section>

        <section className="operations-summary">
          <article><span>待处理总量</span><strong>{summary?.total ?? "—"}</strong><small>当前组织的运营关注事项</small></article>
          <article className="summary-critical"><span>紧急</span><strong>{summary?.critical ?? "—"}</strong><small>需要优先介入</small></article>
          <article><span>高优先级</span><strong>{summary?.high ?? "—"}</strong><small>审批与异常处理</small></article>
          <article><span>普通 / 低优先级</span><strong>{(summary?.normal ?? 0) + (summary?.low ?? 0)}</strong><small>运营跟进事项</small></article>
        </section>

        <section className="operations-panel">
          <div className="operations-panel-heading">
            <div><h2>待处理事项</h2><p>{items.length} / {filteredTotal} 条已加载</p></div>
            <span className="queue-status">{loading ? "正在同步" : "实时读取业务状态"}</span>
          </div>
          <div className="filter-row" aria-label="事项类型">
            {categories.map((item) => <button key={item.id} className={category === item.id ? "selected" : ""} onClick={() => setCategory(item.id)}>{item.label}{item.id !== "all" && summary ? <small>{summary.by_category[item.id] || 0}</small> : null}</button>)}
          </div>
          <div className="filter-row priority-filters" aria-label="优先级">
            {priorities.map((item) => <button key={item.id} className={priority === item.id ? "selected" : ""} onClick={() => setPriority(item.id)}>{item.label}</button>)}
          </div>

          {summary && !summary.is_complete && <div className="error-banner">部分事项来源达到单类读取上限，当前汇总为截断视图。请缩小筛选范围后继续检查。</div>}
          {error && <div className="error-banner">{error}</div>}
          {loading ? <div className="empty-state">正在汇总组织待办…</div> : items.length ? (
            <div className="inbox-list">
              {items.map((item) => (
                <article className="inbox-item" key={item.id}>
                  <span className={`priority-dot ${item.priority}`} />
                  <div className="inbox-main">
                    <div className="inbox-meta"><span>{categoryLabels[item.category]}</span><span>{kindLabels[item.kind] || item.kind}</span><span>{date(item.occurred_at)}</span></div>
                    <h3>{item.title}</h3>
                    <p>{item.description}</p>
                    <small>{item.status ? `当前状态：${item.status}` : ""}{item.run_id ? ` · Run ${item.run_id.slice(0, 8)}` : ""}</small>
                  </div>
                  <div className="inbox-action">
                    <span className={`priority-label ${item.priority}`}>{priorityLabels[item.priority]}</span>
                    <Link href={item.href}>{item.action_label} <span aria-hidden="true">→</span></Link>
                  </div>
                </article>
              ))}
            </div>
          ) : <div className="empty-state">{error ? "暂时无法读取待办事项" : "当前没有待处理事项。组织运行平稳，队列保持安静。"}</div>}

          {hasMore && <button className="load-more" disabled={loadingMore} onClick={() => void loadMore()}>{loadingMore ? "正在加载…" : "加载更多"}</button>}
        </section>
      </main>
      <style jsx>{`
        .operations-page{max-width:1180px;margin:0 auto;padding:30px 34px 56px;color:#25332a}
        .operations-heading{display:flex;align-items:flex-end;justify-content:space-between;gap:20px;margin-bottom:24px}
        .eyebrow{font-size:10px;letter-spacing:.14em;color:#819086;font-weight:700}
        h1{font-size:28px;letter-spacing:-.04em;margin:8px 0}
        .operations-heading p,.operations-panel-heading p{margin:0;color:#7a877e;font-size:12px}
        .refresh-button,.load-more{border:1px solid #dfe7df;border-radius:8px;background:#fff;color:#405548;padding:9px 13px;font-size:12px;cursor:pointer}
        .operations-summary{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin-bottom:18px}
        .operations-summary article{background:#fff;border:1px solid #e8ede8;border-radius:12px;padding:16px;display:flex;flex-direction:column;gap:7px}
        .operations-summary span{font-size:11px;color:#7d8b81}.operations-summary strong{font-size:28px;letter-spacing:-.04em}.operations-summary small{font-size:10px;color:#9aa59d}
        .operations-summary .summary-critical strong{color:#b34f43}
        .operations-panel{background:#fff;border:1px solid #e8ede8;border-radius:14px;padding:18px}
        .operations-panel-heading{display:flex;justify-content:space-between;align-items:center;margin-bottom:16px}
        .operations-panel-heading h2{font-size:16px;margin:0 0 5px}.queue-status{font-size:10px;color:#8a978e}
        .filter-row{display:flex;gap:6px;flex-wrap:wrap;margin:10px 0}
        .filter-row button{border:1px solid #e5eae5;border-radius:7px;background:#fff;color:#68776c;padding:7px 9px;font-size:11px;cursor:pointer}
        .filter-row button.selected{border-color:#9bb8a1;background:#f1f7f2;color:#2e5b3b}
        .filter-row small{margin-left:5px;color:#91a096}
        .priority-filters{margin-bottom:16px}
        .inbox-list{display:flex;flex-direction:column}
        .inbox-item{display:grid;grid-template-columns:9px minmax(0,1fr) auto;gap:13px;padding:16px 3px;border-top:1px solid #edf0ed;align-items:start}
        .priority-dot{width:7px;height:7px;border-radius:50%;margin-top:7px;background:#9ba79e}
        .priority-dot.critical{background:#c65b4d}.priority-dot.high{background:#d59a4c}.priority-dot.normal{background:#789b82}.priority-dot.low{background:#a7b2aa}
        .inbox-meta{display:flex;gap:10px;flex-wrap:wrap;color:#94a097;font-size:10px}
        .inbox-main h3{font-size:13px;margin:7px 0 4px;font-weight:650}.inbox-main p{font-size:11px;color:#758279;margin:0 0 6px}
        .inbox-main small{font-size:10px;color:#9aa59d}
        .inbox-action{display:flex;flex-direction:column;align-items:flex-end;gap:10px;white-space:nowrap}
        .priority-label{font-size:10px;border-radius:5px;padding:4px 6px;background:#f2f4f2;color:#758078}
        .priority-label.critical{background:#fff1ef;color:#b34f43}.priority-label.high{background:#fff7e9;color:#9c6a27}
        .inbox-action a{font-size:11px;color:#426b4c;text-decoration:none}
        .empty-state{padding:42px 10px;text-align:center;color:#8b978e;font-size:12px}
        .error-banner{background:#fff4f1;color:#a34c3f;padding:10px;border-radius:8px;font-size:11px}
        .load-more{display:block;margin:16px auto 0}.load-more:disabled{opacity:.55;cursor:wait}
        @media(max-width:760px){.operations-page{padding:20px 14px 40px}.operations-heading{align-items:flex-start}.operations-summary{grid-template-columns:repeat(2,minmax(0,1fr))}.inbox-item{grid-template-columns:8px minmax(0,1fr)}.inbox-action{grid-column:2;flex-direction:row;align-items:center;justify-content:space-between}.operations-panel{padding:13px}}
      `}</style>
    </WorkbenchShell>
  );
}
