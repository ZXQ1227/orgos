"use client";

import { apiFetch, formatApiError } from "../../lib/api";
import { OrganizationSwitcher } from "../../components/organization-switcher";
import { StatusBadge } from "../../components/status-badge";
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
  if (!response.ok) throw new Error(formatApiError(body.detail, response.status));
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

  if (loading && !organizations.length) return <main className="loading">正在加载运营待办…</main>;
  if (!organizations.length) return <main className="onboarding"><img src="/orgos-logo.png" alt="OrgOS" className="onboarding-logo" /><h1>请先创建公司</h1><Link href="/">返回 OrgOS</Link></main>;

  return (
    <WorkbenchShell
      activePath="/operations"
      workspaceSwitcher={
        <OrganizationSwitcher organizations={organizations} value={orgId} onChange={setOrgId} />
      }
    >
      <main className="content">
        <section className="section-title">
          <div>
            <div className="eyebrow">OPERATIONS / ATTENTION QUEUE</div>
            <h1>运营待办</h1>
            <p>把审批、任务异常、执行故障、恢复和成本问题集中到一个入口。</p>
          </div>
          <button
            type="button"
            className="secondary-button"
            onClick={() => void loadInbox(orgId, category, priority)}
          >
            刷新队列
          </button>
        </section>

        <section className="metric-grid">
          <article className="metric-card"><span>待处理总量</span><strong>{summary?.total ?? "—"}</strong><small>当前组织的运营关注事项</small></article>
          <article className={summary && summary.critical > 0 ? "metric-card is-critical" : "metric-card"}><span>紧急</span><strong>{summary?.critical ?? "—"}</strong><small>需要优先介入</small></article>
          <article className="metric-card"><span>高优先级</span><strong>{summary?.high ?? "—"}</strong><small>审批与异常处理</small></article>
          <article className="metric-card"><span>普通 / 低优先级</span><strong>{(summary?.normal ?? 0) + (summary?.low ?? 0)}</strong><small>运营跟进事项</small></article>
        </section>

        <section className="panel-card">
          <div className="panel-heading">
            <div><h2>待处理事项</h2><p>{items.length} / {filteredTotal} 条已加载</p></div>
            <span className="queue-status">{loading ? "正在同步" : "实时读取业务状态"}</span>
          </div>
          <div className="filter-row" aria-label="事项类型">
            {categories.map((item) => (
              <button
                type="button"
                key={item.id}
                className={category === item.id ? "selected" : ""}
                onClick={() => setCategory(item.id)}
              >
                {item.label}
                {item.id !== "all" && summary ? <small>{summary.by_category[item.id] || 0}</small> : null}
              </button>
            ))}
          </div>
          <div className="filter-row priority-filters" aria-label="优先级">
            {priorities.map((item) => (
              <button
                type="button"
                key={item.id}
                className={priority === item.id ? "selected" : ""}
                onClick={() => setPriority(item.id)}
              >
                {item.label}
              </button>
            ))}
          </div>

          {summary && !summary.is_complete && (
            <div className="alert warning">
              <span>部分事项来源达到单类读取上限，当前汇总为截断视图。请缩小筛选范围后继续检查。</span>
            </div>
          )}
          {error && <div className="alert error" role="alert"><span>{error}</span></div>}
          {loading ? (
            <div className="empty-state">正在汇总组织待办…</div>
          ) : items.length ? (
            <div className="inbox-list">
              {items.map((item) => (
                <article className="inbox-item" key={item.id}>
                  <span className={`priority-dot ${item.priority}`} aria-hidden="true" />
                  <div className="inbox-main">
                    <div className="inbox-meta">
                      <span>{categoryLabels[item.category]}</span>
                      <span>{kindLabels[item.kind] || item.kind}</span>
                      <span>{date(item.occurred_at)}</span>
                    </div>
                    <h3>{item.title}</h3>
                    <p>{item.description}</p>
                    <small>
                      {item.status ? `当前状态：${item.status}` : ""}
                      {item.run_id ? ` · Run ${item.run_id.slice(0, 8)}` : ""}
                    </small>
                  </div>
                  <div className="inbox-action">
                    <StatusBadge
                      status={item.priority}
                      label={priorityLabels[item.priority]}
                      tone={item.priority === "low" ? "neutral" : undefined}
                    />
                    <Link href={item.href}>
                      {item.action_label} <span aria-hidden="true">→</span>
                    </Link>
                  </div>
                </article>
              ))}
            </div>
          ) : (
            <div className="empty-state">
              {error ? "暂时无法读取待办事项" : "当前没有待处理事项。组织运行平稳，队列保持安静。"}
            </div>
          )}

          {hasMore && (
            <div style={{ display: "flex", justifyContent: "center" }}>
              <button
                type="button"
                className="secondary-button load-more"
                disabled={loadingMore}
                onClick={() => void loadMore()}
              >
                {loadingMore ? "正在加载…" : "加载更多"}
              </button>
            </div>
          )}
        </section>
      </main>
    </WorkbenchShell>
  );
}
