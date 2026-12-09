"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Icon } from "../../components/icon";
import { OrganizationSwitcher } from "../../components/organization-switcher";
import { Field, Notices, PageHeader, SegmentedTabs } from "../../components/page-parts";
import { useReasonDialog } from "../../components/reason-dialog";
import { SideDrawer } from "../../components/side-drawer";
import { StatusBadge } from "../../components/status-badge";
import { WorkbenchShell } from "../../components/workbench-shell";
import { ApiError, apiJson, errorMessage, postJson } from "../../lib/api";
import { patchQuery, readQueryParam, useOrganizations } from "../../lib/use-organizations";

type Agent = { id: string; display_name: string; provider?: string | null; model?: string | null };
type Task = { id: string; title: string; status: string; owner_agent_id?: string | null; risk_level: string };
type Run = {
  id: string;
  task_id: string;
  agent_id: string;
  status: string;
  risk_level: string;
  attempt_count: number;
  max_attempts: number;
  input_tokens: number;
  output_tokens: number;
  total_cost_micros: number | null;
  cost_status: string;
  error_code?: string | null;
  error_message?: string | null;
  approved_by?: string | null;
  approval_reason?: string | null;
  cancel_requested_at?: string | null;
  created_at: string;
  started_at?: string | null;
  completed_at?: string | null;
};
type Event = { id: string; event_type: string; payload: Record<string, unknown>; occurred_at: string };
type Deliverable = { id: string; kind: string; title: string; content: string; content_hash: string; created_at: string };
type ToolCall = {
  id: string;
  tool_code: string;
  tool_version: string;
  status: string;
  risk_level: string;
  requires_approval: boolean;
  input_json: Record<string, unknown>;
  input_hash: string;
  result_json: Record<string, unknown> | null;
  output_hash: string | null;
  error_code: string | null;
  error_message: string | null;
  approved_by: string | null;
  approved_at: string | null;
  approval_expires_at: string | null;
  approval_reason: string | null;
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
};
type ToolAuditEvent = {
  id: string;
  actor_type: string;
  actor_id: string;
  action: string;
  payload: Record<string, unknown>;
  occurred_at: string;
};
type Policy = {
  organization_id: string;
  monthly_budget_micros: number | null;
  max_run_cost_micros: number | null;
  max_active_runs: number;
  paused: boolean;
  pause_reason: string | null;
};
type Usage = {
  currency: string;
  total_cost_micros: number;
  priced_cost_micros: number;
  unpriced_runs: number;
  input_tokens: number;
  output_tokens: number;
  active_runs: number;
  completed_runs: number;
  failed_runs: number;
  period_start: string;
  period_end: string;
};
type RecoveryEvent = {
  id: string;
  event_type: string;
  actor_id: string;
  payload: Record<string, unknown>;
  event_hash: string;
  previous_event_hash?: string | null;
  occurred_at: string;
};
type RecoveryCase = {
  id: string;
  tool_call_id: string;
  status: string;
  episode: number;
  opened_reason: string;
  version: number;
  resolved_outcome?: string | null;
  resolution_action?: string | null;
  chain_valid: boolean;
  events: RecoveryEvent[];
};

type ExecTab = "runs" | "recovery";
type RunFilter = "all" | "awaiting_approval" | "active" | "failed" | "unknown_outcome" | "completed";

const labels: Record<string, string> = {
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
const activeStatuses = ["awaiting_approval", "queued", "running", "retry_wait"];

function money(micros: number | null | undefined) {
  return micros === null || micros === undefined ? "未计价" : `$${(micros / 1_000_000).toFixed(4)}`;
}
function formatDate(value?: string | null) {
  return value ? new Date(value).toLocaleString() : "尚未发生";
}
function dollars(value: number | null) {
  return value === null ? "" : (value / 1_000_000).toFixed(2);
}

export default function ExecutionConsole() {
  const { organizations, orgId, setOrgId, loading: orgsLoading, error: orgsError } = useOrganizations();
  const { open: openDialog, dialog } = useReasonDialog();
  const loadSeq = useRef(0);
  const detailSeq = useRef(0);

  const [tab, setTab] = useState<ExecTab>("runs");
  const [governanceOpen, setGovernanceOpen] = useState(false);
  const [governanceError, setGovernanceError] = useState("");
  const [runFilter, setRunFilter] = useState<RunFilter>("all");
  const [requestedTaskId, setRequestedTaskId] = useState("");
  const [requestedRunId, setRequestedRunId] = useState("");
  const [requestedRecoveryId, setRequestedRecoveryId] = useState("");
  const [returnTo, setReturnTo] = useState("/tasks");

  const [agents, setAgents] = useState<Agent[]>([]);
  const [tasks, setTasks] = useState<Task[]>([]);
  const [runs, setRuns] = useState<Run[]>([]);
  const [policy, setPolicy] = useState<Policy | null>(null);
  const [usage, setUsage] = useState<Usage | null>(null);

  const [selectedRunId, setSelectedRunId] = useState("");
  const [events, setEvents] = useState<Event[]>([]);
  const [deliverables, setDeliverables] = useState<Deliverable[]>([]);
  const [toolCalls, setToolCalls] = useState<ToolCall[]>([]);
  const [toolAudits, setToolAudits] = useState<Record<string, ToolAuditEvent[]>>({});

  const [recoveryCases, setRecoveryCases] = useState<RecoveryCase[]>([]);
  const [recoveryError, setRecoveryError] = useState("");
  const [selectedRecoveryId, setSelectedRecoveryId] = useState("");
  const [evidenceSource, setEvidenceSource] = useState("");
  const [evidenceSummary, setEvidenceSummary] = useState("");
  const [evidenceReference, setEvidenceReference] = useState("");
  const [evidenceDetails, setEvidenceDetails] = useState("{}");

  const [monthly, setMonthly] = useState("");
  const [perRun, setPerRun] = useState("");
  const [maxActive, setMaxActive] = useState("5");
  const [paused, setPaused] = useState(false);
  const [pauseReason, setPauseReason] = useState("");

  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => {
    const t = readQueryParam("tab");
    const drawer = readQueryParam("drawer");
    const taskId = readQueryParam("taskId");
    const runId = readQueryParam("runId");
    const recId = readQueryParam("recoveryCaseId");
    const reqReturn = readQueryParam("returnTo");
    setRequestedTaskId(taskId);
    setRequestedRunId(runId);
    setRequestedRecoveryId(recId);
    if (reqReturn === "/tasks" || reqReturn.startsWith("/tasks?") || reqReturn === "/operations" || reqReturn.startsWith("/operations?")) {
      setReturnTo(reqReturn);
    }
    if (recId || t === "recovery") setTab("recovery");
    else setTab("runs");
    if (t === "governance" || drawer === "governance") setGovernanceOpen(true);
  }, []);

  const switchTab = (next: ExecTab) => {
    setTab(next);
    patchQuery({ tab: next === "runs" ? null : next });
  };

  const openGovernanceDrawer = () => {
    setGovernanceError("");
    setGovernanceOpen(true);
    patchQuery({ drawer: "governance" });
  };

  const closeGovernanceDrawer = () => {
    setGovernanceOpen(false);
    setGovernanceError("");
    patchQuery({ drawer: null, tab: tab === "runs" ? null : tab });
  };

  const refresh = useCallback(async (id: string, syncPolicyForm = false) => {
    if (!id) return;
    const seq = ++loadSeq.current;
    const root = `/organizations/${id}`;
    const [a, t, r, p, u] = await Promise.all([
      apiJson<Agent[]>(`${root}/agents`),
      apiJson<Task[]>(`${root}/tasks`),
      apiJson<Run[]>(`${root}/execution-runs?limit=200`),
      apiJson<Policy>(`${root}/runtime-policy`),
      apiJson<Usage>(`${root}/runtime-usage`),
    ]);
    if (seq !== loadSeq.current) return;
    setAgents(a);
    setTasks(t);
    setRuns(r);
    setPolicy(p);
    setUsage(u);
    if (syncPolicyForm) {
      setMonthly(dollars(p.monthly_budget_micros));
      setPerRun(dollars(p.max_run_cost_micros));
      setMaxActive(String(p.max_active_runs));
      setPaused(p.paused);
      setPauseReason(p.pause_reason || "");
    }
    setSelectedRunId((current) => {
      if (requestedRunId && r.some((x) => x.id === requestedRunId)) return requestedRunId;
      if (current && r.some((x) => x.id === current)) return current;
      if (requestedTaskId) {
        const matching = r.filter((x) => x.task_id === requestedTaskId);
        if (matching.length) return matching[0].id;
      }
      return r[0]?.id || "";
    });

    // Load open recovery cases independently so missing recovery scope never blocks the execution console.
    try {
      const cases = await apiJson<RecoveryCase[]>(`${root}/tool-recovery/cases?status=open`);
      if (seq !== loadSeq.current) return;
      setRecoveryCases(cases);
      setRecoveryError("");
      setSelectedRecoveryId((current) => {
        if (requestedRecoveryId && cases.some((c) => c.id === requestedRecoveryId)) return requestedRecoveryId;
        if (current && cases.some((c) => c.id === current)) return current;
        return cases[0]?.id || "";
      });
    } catch (cause) {
      if (seq !== loadSeq.current) return;
      setRecoveryCases([]);
      setRecoveryError(
        cause instanceof ApiError && (cause.status === 401 || cause.status === 403)
          ? "需要具备 tool.recovery.manage 权限的短时 Bearer Token 才能查看异常恢复案例。"
          : errorMessage(cause, "恢复案例读取失败"),
      );
    }
  }, [requestedRunId, requestedTaskId, requestedRecoveryId]);

  useEffect(() => {
    setAgents([]);
    setTasks([]);
    setRuns([]);
    setPolicy(null);
    setUsage(null);
    setSelectedRunId("");
    setEvents([]);
    setDeliverables([]);
    setToolCalls([]);
    setToolAudits({});
    setRecoveryCases([]);
    setSelectedRecoveryId("");
    setRecoveryError("");
    setGovernanceOpen(false);
    setGovernanceError("");
    setError("");
    setNotice("");
    if (!orgId) {
      setLoading(false);
      return;
    }
    setLoading(true);
    let active = true;
    const load = (syncPolicy: boolean) =>
      refresh(orgId, syncPolicy).catch((cause) => { if (active) setError(errorMessage(cause, "执行数据加载失败")); });
    void load(true).finally(() => { if (active) setLoading(false); });
    const timer = window.setInterval(() => void load(false), 10000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [orgId, refresh]);

  useEffect(() => {
    if (!orgId || !selectedRunId) {
      setEvents([]);
      setDeliverables([]);
      setToolCalls([]);
      setToolAudits({});
      return;
    }
    const seq = ++detailSeq.current;
    let active = true;
    Promise.all([
      apiJson<Event[]>(`/organizations/${orgId}/execution-runs/${selectedRunId}/events`),
      apiJson<Deliverable[]>(`/organizations/${orgId}/execution-runs/${selectedRunId}/deliverables`),
      apiJson<ToolCall[]>(`/organizations/${orgId}/execution-runs/${selectedRunId}/tool-calls`),
    ])
      .then(async ([ev, deliv, calls]) => {
        if (!active || seq !== detailSeq.current) return;
        setEvents(ev);
        setDeliverables(deliv);
        setToolCalls(calls);
        const auditRows = await Promise.all(
          calls.map(async (call) => [
            call.id,
            await apiJson<ToolAuditEvent[]>(`/organizations/${orgId}/execution-runs/${selectedRunId}/tool-calls/${call.id}/audit-events`),
          ] as const),
        );
        if (active && seq === detailSeq.current) setToolAudits(Object.fromEntries(auditRows));
      })
      .catch((cause) => { if (active && seq === detailSeq.current) setError(errorMessage(cause, "运行详情加载失败")); });
    return () => { active = false; };
  }, [orgId, selectedRunId, runs]);

  const agentMap = useMemo(() => new Map(agents.map((a) => [a.id, a.display_name])), [agents]);
  const taskMap = useMemo(() => new Map(tasks.map((t) => [t.id, t.title])), [tasks]);
  const requestedTask = tasks.find((t) => t.id === requestedTaskId) || null;
  const selectedRun = runs.find((r) => r.id === selectedRunId) || null;
  const selectedRecovery = recoveryCases.find((c) => c.id === selectedRecoveryId) || null;

  const pendingRuns = useMemo(() => runs.filter((r) => r.status === "awaiting_approval"), [runs]);
  const runningCount = useMemo(() => runs.filter((r) => r.status === "running").length, [runs]);
  const visibleRuns = useMemo(() => {
    if (runFilter === "all") return runs;
    if (runFilter === "active") return runs.filter((r) => activeStatuses.includes(r.status));
    return runs.filter((r) => r.status === runFilter);
  }, [runs, runFilter]);

  async function act(fn: () => Promise<void>, message: string, syncPolicy = false) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await fn();
      setNotice(message);
      await refresh(orgId, syncPolicy);
    } catch (cause) {
      setError(errorMessage(cause));
    } finally {
      setBusy(false);
    }
  }

  async function createRun(task: Task) {
    await act(async () => {
      const run = await postJson<Run>(`/organizations/${orgId}/tasks/${task.id}/execution-runs`, {
        idempotency_key: crypto.randomUUID(),
      });
      setSelectedRunId(run.id);
      setRequestedRunId(run.id);
    }, "执行已创建");
  }

  function requestRunApproval(run: Run, approved: boolean) {
    openDialog({
      title: approved ? "批准 Agent 执行" : "拒绝 Agent 执行",
      description: `任务：${taskMap.get(run.task_id) || run.task_id} · Agent：${agentMap.get(run.agent_id) || run.agent_id} · 风险：${riskLabels[run.risk_level] || run.risk_level}`,
      confirmLabel: approved ? "确认批准" : "确认拒绝",
      tone: approved ? "primary" : "danger",
      reasonLabel: approved ? "审批理由（必填）" : "拒绝原因（必填）",
      onConfirm: async ({ reason }) => {
        await postJson(`/organizations/${orgId}/tasks/${run.task_id}/execution-runs/${run.id}/approval`, { approved, reason });
        await refresh(orgId);
        setNotice(approved ? "已批准执行" : "已拒绝执行");
      },
    });
  }

  function requestRunCancel(run: Run) {
    openDialog({
      title: "请求取消运行",
      description: "将向执行控制面发送取消请求；已在下游发出的请求不会被强制中断，状态以服务端返回为准。",
      confirmLabel: "确认取消",
      tone: "danger",
      reasonLabel: "取消原因（必填）",
      defaultReason: "人工暂停任务",
      onConfirm: async ({ reason }) => {
        await postJson(`/organizations/${orgId}/execution-runs/${run.id}/cancel`, { reason });
        await refresh(orgId);
        setNotice("取消请求已提交");
      },
    });
  }

  function requestRunRetry(run: Run) {
    openDialog({
      title: "人工重试运行",
      description: "将按服务端策略重新排队执行，保留原任务的审计上下文。",
      confirmLabel: "确认重试",
      tone: "primary",
      reasonLabel: "重试原因（必填）",
      defaultReason: "修复问题后人工重试",
      onConfirm: async ({ reason }) => {
        const updated = await postJson<Run>(`/organizations/${orgId}/execution-runs/${run.id}/retry`, { reason });
        setSelectedRunId(updated.id);
        await refresh(orgId);
        setNotice("已重新提交执行");
      },
    });
  }

  async function addRecoveryEvidence() {
    if (!selectedRecovery) return;
    let details: Record<string, unknown>;
    try {
      details = JSON.parse(evidenceDetails);
    } catch {
      setError("证据详情必须是有效 JSON");
      return;
    }
    await act(async () => {
      await postJson(`/organizations/${orgId}/tool-recovery/cases/${selectedRecovery.id}/evidence`, {
        evidence_type: "downstream_lookup",
        source: evidenceSource.trim(),
        reference: evidenceReference.trim() || null,
        summary: evidenceSummary.trim(),
        details,
      });
      setEvidenceSource("");
      setEvidenceReference("");
      setEvidenceSummary("");
      setEvidenceDetails("{}");
    }, "调查记录已追加（仅供参考，不替代签名下游回执）");
  }

  function requestRecoveryDecision(outcome: "confirmed_succeeded" | "confirmed_not_executed" | "inconclusive") {
    if (!selectedRecovery) return;
    const meta = {
      confirmed_succeeded: {
        title: "裁决：确认外部已成功",
        description: `基于案例 v${selectedRecovery.version} · Episode ${selectedRecovery.episode}。需要提供符合原工具输出契约且与签名回执绑定的结果 JSON。`,
        confirmLabel: "确认已成功",
        tone: "primary" as const,
      },
      confirmed_not_executed: {
        title: "裁决：确认未执行并重新排队",
        description: `基于案例 v${selectedRecovery.version} · Episode ${selectedRecovery.episode}。必须具备当前 Episode 的可信回执；系统会保留原 ToolCall 与 Idempotency Key 并清除旧审批。`,
        confirmLabel: "确认未执行，重新排队",
        tone: "primary" as const,
      },
      inconclusive: {
        title: "记录：结果仍不明确，继续调查",
        description: `基于案例 v${selectedRecovery.version}。案例将保持打开，不会触发任何重放。`,
        confirmLabel: "记录暂缓决定",
        tone: "danger" as const,
      },
    }[outcome];

    openDialog({
      ...meta,
      reasonLabel: "核实依据与决策理由（必填）",
      json: outcome === "confirmed_succeeded"
        ? { label: "已核实的下游结果 JSON", defaultValue: "{}", hint: "须符合原 ToolCall 的不可变输出契约" }
        : undefined,
      onConfirm: async ({ reason, json }) => {
        await postJson(`/organizations/${orgId}/tool-recovery/cases/${selectedRecovery.id}/resolve`, {
          expected_version: selectedRecovery.version,
          outcome,
          reason,
          verified_result: json || null,
        });
        await refresh(orgId);
        setNotice(outcome === "inconclusive" ? "已记录暂缓决定" : "恢复决策已提交");
      },
    });
  }

  async function savePolicy() {
    setBusy(true);
    setGovernanceError("");
    setError("");
    setNotice("");
    try {
      const monthlyValue = monthly.trim() ? Math.round(Number(monthly) * 1_000_000) : null;
      const runValue = perRun.trim() ? Math.round(Number(perRun) * 1_000_000) : null;
      if (monthlyValue !== null && runValue === null) throw new Error("启用月度预算时必须设置单次运行成本上限");
      if (monthlyValue !== null && runValue !== null && runValue > monthlyValue) throw new Error("单次运行上限不能大于月度预算");
      if (!Number.isFinite(Number(maxActive)) || Number(maxActive) < 1) throw new Error("最大并发数必须大于 0");
      if (paused && !pauseReason.trim()) throw new Error("暂停组织执行时请填写暂停原因");
      await postJson(
        `/organizations/${orgId}/runtime-policy`,
        {
          monthly_budget_micros: monthlyValue,
          max_run_cost_micros: runValue,
          max_active_runs: Number(maxActive),
          paused,
          pause_reason: paused ? pauseReason.trim() : null,
        },
        "PUT",
      );
      await refresh(orgId, true);
      setNotice("治理策略已保存");
      closeGovernanceDrawer();
    } catch (cause) {
      setGovernanceError(errorMessage(cause, "治理策略保存失败"));
    } finally {
      setBusy(false);
    }
  }

  if (orgsLoading || (loading && !runs.length && !policy)) return <main className="loading">正在加载执行控制台…</main>;
  if (!organizations.length) {
    return (
      <main className="onboarding">
        <img src="/orgos-logo.png" alt="OrgOS" className="onboarding-logo" />
        <h1>请先创建公司</h1>
        <Link href="/">返回 OrgOS</Link>
      </main>
    );
  }

  const taskHasNoRuns = Boolean(requestedTask && !runs.some((r) => r.task_id === requestedTask.id));

  return (
    <WorkbenchShell
      activePath="/execution"
      workspaceSwitcher={<OrganizationSwitcher organizations={organizations} value={orgId} onChange={setOrgId} ariaLabel="切换公司" />}
      headerActions={
        <button type="button" className="icon-button" title="刷新数据" aria-label="刷新数据" onClick={() => void refresh(orgId, true)}>
          <Icon name="refresh" size={15} />
        </button>
      }
    >
      <main className="content">
        <PageHeader
          eyebrow="EXECUTION & RECOVERY"
          title="执行"
          detail="检视 Durable AgentRuns、执行审批、交付物与异常恢复（unknown_outcome）。每 10 秒自动同步。"
          actions={
            <button type="button" className="secondary-button compact" onClick={openGovernanceDrawer}>
              预算与治理
            </button>
          }
        />

        <section className="metric-grid">
          <article className="metric-card"><span>执行中</span><strong>{runningCount}</strong><small>当前正在运行的 Agent</small></article>
          <article className="metric-card"><span>等待审批</span><strong>{pendingRuns.length}</strong><small>高风险执行需人工确认</small></article>
          <article className={recoveryCases.length > 0 ? "metric-card is-critical" : "metric-card"}>
            <span>待核实恢复</span><strong>{recoveryCases.length}</strong><small>unknown_outcome 案例</small>
          </article>
          <article className="metric-card">
            <span>本月已计价成本</span><strong>{money(usage?.priced_cost_micros)}</strong>
            <small>{usage?.unpriced_runs || 0} 次未计价运行</small>
          </article>
        </section>

        {policy?.paused && (
          <div className="runtime-banner danger" role="alert">
            <strong>组织执行已暂停</strong>
            <span>{policy.pause_reason || "管理员暂停了 Agent 执行"}</span>
            <button type="button" className="secondary-button compact" onClick={openGovernanceDrawer}>调整策略 →</button>
          </div>
        )}

        <SegmentedTabs
          label="执行控制台视图"
          value={tab}
          onChange={switchTab}
          tabs={[
            { id: "runs", label: "运行", count: runs.length },
            { id: "recovery", label: "异常恢复", count: recoveryCases.length },
          ]}
          trailing={requestedTaskId ? <Link className="text-button" href={returnTo}>← 返回任务</Link> : undefined}
        />

        <Notices error={error || orgsError} notice={notice} onClearError={() => setError("")} onClearNotice={() => setNotice("")} />

        {tab === "runs" && (
          <>
            {requestedTaskId && (
              <section className="panel-card task-context-panel">
                <div className="panel-heading">
                  <div>
                    <div className="eyebrow">TASK CONTEXT</div>
                    <h2>{requestedTask?.title || "任务上下文"}</h2>
                    <p>{requestedTask ? `任务状态：${requestedTask.status} · ${requestedTask.id}` : "任务未在当前组织中找到，或当前账号无权访问。"}</p>
                  </div>
                  <StatusBadge status={selectedRun?.status || "neutral"} label={selectedRun ? (labels[selectedRun.status] || selectedRun.status) : "尚无运行记录"} />
                </div>
                {requestedTask && taskHasNoRuns && (
                  <div className="runtime-banner">
                    <strong>该任务尚无执行记录</strong>
                    <span>
                      {requestedTask.status === "ready" && requestedTask.owner_agent_id
                        ? "任务已分派，可直接创建一次受控执行。"
                        : "当前任务尚未分派或未就绪，请先在任务页完成分派。"}
                    </span>
                    {requestedTask.status === "ready" && requestedTask.owner_agent_id && (
                      <button type="button" className="primary-button compact" disabled={busy || policy?.paused} onClick={() => void createRun(requestedTask)}>
                        创建执行
                      </button>
                    )}
                  </div>
                )}
              </section>
            )}

            <div className="runtime-inspector">
              <section className="panel-card run-list">
                <div className="panel-heading">
                  <div><h2>运行列表</h2><p>{visibleRuns.length} / {runs.length} 条记录</p></div>
                </div>
                <div className="run-filter-row" role="group" aria-label="运行状态筛选">
                  {([
                    { id: "all", label: "全部" },
                    { id: "awaiting_approval", label: `待审批 (${pendingRuns.length})` },
                    { id: "active", label: "活跃" },
                    { id: "unknown_outcome", label: "待核实" },
                    { id: "failed", label: "失败" },
                    { id: "completed", label: "已完成" },
                  ] as const).map((item) => (
                    <button
                      type="button"
                      key={item.id}
                      className={runFilter === item.id ? "active" : ""}
                      onClick={() => setRunFilter(item.id)}
                    >
                      {item.label}
                    </button>
                  ))}
                </div>
                {visibleRuns.map((run) => (
                  <button
                    type="button"
                    key={run.id}
                    className={selectedRunId === run.id ? "runtime-run-card selected" : "runtime-run-card"}
                    onClick={() => setSelectedRunId(run.id)}
                  >
                    <span className={`status-dot ${run.status}`} />
                    <span className="grow">
                      <strong>{taskMap.get(run.task_id) || "任务"}</strong>
                      <small>{agentMap.get(run.agent_id) || "Agent"} · {formatDate(run.created_at)}</small>
                    </span>
                    <StatusBadge status={run.status} label={labels[run.status] || run.status} />
                  </button>
                ))}
                {!visibleRuns.length && <div className="empty-state">当前筛选下暂无运行记录。</div>}
              </section>

              <section className="panel-card run-detail">
                {selectedRun ? (
                  <>
                    <div className="panel-heading">
                      <div>
                        <h2>{taskMap.get(selectedRun.task_id) || "任务执行"}</h2>
                        <p>{selectedRun.id}</p>
                      </div>
                      <StatusBadge status={selectedRun.status} label={labels[selectedRun.status] || selectedRun.status} dot={selectedRun.status === "running"} />
                    </div>
                    <div className="run-facts">
                      <div><small>Agent</small><strong>{agentMap.get(selectedRun.agent_id) || selectedRun.agent_id}</strong></div>
                      <div><small>风险</small><strong>{riskLabels[selectedRun.risk_level] || selectedRun.risk_level}</strong></div>
                      <div><small>尝试次数</small><strong>{selectedRun.attempt_count}/{selectedRun.max_attempts}</strong></div>
                      <div><small>成本</small><strong>{money(selectedRun.total_cost_micros)}</strong></div>
                      <div><small>输入 Token</small><strong>{selectedRun.input_tokens.toLocaleString()}</strong></div>
                      <div><small>输出 Token</small><strong>{selectedRun.output_tokens.toLocaleString()}</strong></div>
                    </div>

                    {selectedRun.status === "unknown_outcome" && (
                      <div className="alert warning" role="alert">
                        <span>此次运行包含结果待核实（unknown_outcome）的外部操作，系统不会自动重放。请切换到「异常恢复」核验下游证据后再裁决。</span>
                        <button type="button" className="text-button" onClick={() => switchTab("recovery")}>前往异常恢复 →</button>
                      </div>
                    )}
                    {selectedRun.error_message && (
                      <div className="runtime-banner danger">
                        <strong>{selectedRun.error_code || "执行失败"}</strong>
                        <span>{selectedRun.error_message}</span>
                      </div>
                    )}
                    {selectedRun.approval_reason && (
                      <div className="runtime-banner">
                        <strong>审批记录 · {selectedRun.approved_by}</strong>
                        <span>{selectedRun.approval_reason}</span>
                      </div>
                    )}

                    <div className="runtime-actions">
                      {selectedRun.status === "awaiting_approval" && (
                        <>
                          <button type="button" className="primary-button compact" disabled={busy} onClick={() => requestRunApproval(selectedRun, true)}>批准执行</button>
                          <button type="button" className="subtle-danger" disabled={busy} onClick={() => requestRunApproval(selectedRun, false)}>拒绝</button>
                        </>
                      )}
                      {activeStatuses.includes(selectedRun.status) && !selectedRun.cancel_requested_at && (
                        <button type="button" className="subtle-danger" disabled={busy} onClick={() => requestRunCancel(selectedRun)}>请求取消</button>
                      )}
                      {selectedRun.cancel_requested_at && <StatusBadge status="cancelled" label="已请求取消" />}
                      {["failed", "cancelled"].includes(selectedRun.status) && (
                        <button type="button" className="primary-button compact" disabled={busy || policy?.paused} onClick={() => requestRunRetry(selectedRun)}>人工重试</button>
                      )}
                    </div>

                    <div className="runtime-section provider-timeline">
                      <h3>Provider Turn 时间线</h3>
                      {events.filter((ev) => ev.event_type === "provider.turn").map((ev, index) => {
                        const turn = ev.payload;
                        const attemptTurnIndex =
                          events.filter((item) => item.event_type === "provider.turn" && item.payload.attempt === turn.attempt)
                            .findIndex((item) => item.id === ev.id) + 1;
                        const providerStarted = events.find(
                          (item) => item.event_type === "provider.started" && item.payload.attempt === turn.attempt && item.payload.turn === attemptTurnIndex,
                        );
                        const providerDuration = providerStarted
                          ? Math.max(0, new Date(ev.occurred_at).getTime() - new Date(providerStarted.occurred_at).getTime())
                          : null;
                        const linkedTool = turn.tool_call_count
                          ? toolCalls.filter((call) => call.created_at >= ev.occurred_at).sort((a, b) => a.created_at.localeCompare(b.created_at))[0]
                          : undefined;
                        const duration = linkedTool?.started_at && linkedTool?.completed_at
                          ? Math.max(0, new Date(linkedTool.completed_at).getTime() - new Date(linkedTool.started_at).getTime())
                          : null;
                        return (
                          <article className="provider-turn-card" key={ev.id}>
                            <div className="provider-turn-head">
                              <strong>Turn {index + 1}</strong>
                              <StatusBadge status="neutral" label={String(turn.finish_reason || "unknown")} />
                              <small>{formatDate(ev.occurred_at)}</small>
                            </div>
                            <div className="provider-turn-metrics">
                              <span>输入 {String(turn.input_tokens ?? "未知")} tokens</span>
                              <span>输出 {String(turn.output_tokens ?? "未知")} tokens</span>
                              <span>成本 {turn.cost_micros === null || turn.cost_micros === undefined ? "未计价" : money(Number(turn.cost_micros))}</span>
                              <span>模型耗时 {providerDuration === null ? "未知" : providerDuration < 1000 ? `${providerDuration} ms` : `${(providerDuration / 1000).toFixed(2)} s`}</span>
                            </div>
                            {linkedTool && (
                              <div className="provider-tool-card">
                                <div className="provider-turn-head">
                                  <strong>模型调用 · {linkedTool.tool_code}</strong>
                                  <StatusBadge status={linkedTool.status} label={labels[linkedTool.status] || linkedTool.status} />
                                </div>
                                <div className="provider-tool-grid">
                                  <div><small>参数</small><pre>{JSON.stringify(linkedTool.input_json, null, 2)}</pre></div>
                                  <div>
                                    <small>审批</small>
                                    <p>{linkedTool.requires_approval ? `${linkedTool.approved_by || "待审批"} · ${linkedTool.approval_reason || "暂无审批理由"}` : "无需人工审批"}</p>
                                    {linkedTool.approved_at && <small>审批时间：{formatDate(linkedTool.approved_at)}</small>}
                                  </div>
                                  <div><small>执行结果</small><pre>{JSON.stringify(linkedTool.result_json ?? { error: linkedTool.error_code, message: linkedTool.error_message }, null, 2)}</pre></div>
                                  <div><small>执行耗时</small><strong>{duration === null ? "尚未完成" : duration < 1000 ? `${duration} ms` : `${(duration / 1000).toFixed(2)} s`}</strong></div>
                                </div>
                                <div className="provider-hashes">
                                  <span>Input SHA256 <code>{linkedTool.input_hash}</code></span>
                                  <span>Output SHA256 <code>{linkedTool.output_hash || "尚无输出"}</code></span>
                                </div>
                                <details className="provider-audit">
                                  <summary>审计事件（{(toolAudits[linkedTool.id] || []).length}）</summary>
                                  {(toolAudits[linkedTool.id] || []).map((audit) => (
                                    <div className="provider-audit-row" key={audit.id}>
                                      <strong>{audit.action}</strong>
                                      <small>{audit.actor_type} · {audit.actor_id} · {formatDate(audit.occurred_at)}</small>
                                      <pre>{JSON.stringify(audit.payload, null, 2)}</pre>
                                    </div>
                                  ))}
                                  {!(toolAudits[linkedTool.id] || []).length && <p>暂无审计事件</p>}
                                </details>
                              </div>
                            )}
                          </article>
                        );
                      })}
                      {!events.some((ev) => ev.event_type === "provider.turn") && <div className="empty-state">尚无 Provider Turn。</div>}
                    </div>

                    <div className="runtime-section">
                      <h3>执行事件</h3>
                      {events.map((ev) => (
                        <div className="timeline-row" key={ev.id}>
                          <span className="timeline-dot" />
                          <div>
                            <strong>{ev.event_type}</strong>
                            <small>{formatDate(ev.occurred_at)}</small>
                            {Object.keys(ev.payload).length > 0 && <pre>{JSON.stringify(ev.payload, null, 2)}</pre>}
                          </div>
                        </div>
                      ))}
                      {!events.length && <div className="empty-state">暂无事件。</div>}
                    </div>

                    <div className="runtime-section">
                      <h3>交付物</h3>
                      {deliverables.map((item) => (
                        <article className="deliverable" key={item.id}>
                          <div className="deliverable-head">
                            <strong>{item.title}</strong>
                            <small>SHA256 · {item.content_hash.slice(0, 16)}…</small>
                          </div>
                          <pre>{item.content}</pre>
                        </article>
                      ))}
                      {!deliverables.length && <div className="empty-state">Agent 尚未提交交付物。</div>}
                    </div>
                  </>
                ) : (
                  <div className="empty-state">从左侧选择一条运行记录查看详情、审批、事件和交付物。</div>
                )}
              </section>
            </div>
          </>
        )}

        {tab === "recovery" && (
          <section className="panel-card">
            <div className="panel-heading">
              <div>
                <h2>Unknown Outcome 异常恢复</h2>
                <p>{recoveryCases.length} 个待核实案例 · 下游状态不确定时不会自动重放，须先核验可信证据再人工裁决</p>
              </div>
              <StatusBadge status="unknown_outcome" label="不自动重放" />
            </div>

            {recoveryError ? (
              <div className="alert warning" role="alert"><span>{recoveryError}</span></div>
            ) : recoveryCases.length === 0 ? (
              <div className="empty-state">当前没有待核实的异常恢复案例。</div>
            ) : (
              <div className="recovery-layout">
                <div className="recovery-case-list">
                  {recoveryCases.map((item) => (
                    <button
                      type="button"
                      key={item.id}
                      className={selectedRecoveryId === item.id ? "recovery-case selected" : "recovery-case"}
                      onClick={() => setSelectedRecoveryId(item.id)}
                    >
                      <strong>{item.opened_reason}</strong>
                      <small>{item.tool_call_id.slice(0, 8)} · Episode {item.episode} · v{item.version}</small>
                    </button>
                  ))}
                </div>
                {selectedRecovery && (
                  <div className="recovery-detail">
                    <div className="tool-card-top">
                      <strong>核实案例 {selectedRecovery.id.slice(0, 8)} · Episode {selectedRecovery.episode} · v{selectedRecovery.version}</strong>
                      <StatusBadge
                        status={selectedRecovery.chain_valid ? "verified" : "failed"}
                        label={selectedRecovery.chain_valid ? "审计链有效" : "审计链异常"}
                      />
                    </div>
                    <p>Tool Call：<code>{selectedRecovery.tool_call_id}</code> · 事件记录：{selectedRecovery.events.length} 条</p>

                    <div className="recovery-events">
                      {selectedRecovery.events.map((ev) => (
                        <div key={ev.id} className="recovery-event">
                          <strong>{ev.event_type}</strong>
                          <small>{ev.actor_id} · {formatDate(ev.occurred_at)}</small>
                          <code>{ev.event_hash}</code>
                          {typeof ev.payload.summary === "string" && <p>{ev.payload.summary}</p>}
                          {typeof ev.payload.reason === "string" && <p>{ev.payload.reason}</p>}
                          <pre>{JSON.stringify(ev.payload, null, 2)}</pre>
                        </div>
                      ))}
                    </div>

                    <div className="recovery-evidence-form">
                      <h3>追加调查记录</h3>
                      <p>此表单记录人工核验信息，不会自动成为可信回执。用于恢复决策的外部证据必须由已配置的下游适配器提交组织级签名；未签名记录仅供参考。</p>
                      <Field label="证据来源"><input value={evidenceSource} onChange={(e) => setEvidenceSource(e.target.value)} placeholder="例如 billing-api" /></Field>
                      <Field label="外部请求 ID / 流水号（可选）"><input value={evidenceReference} onChange={(e) => setEvidenceReference(e.target.value)} placeholder="交易或调用流水号" /></Field>
                      <Field label="事实摘要"><textarea rows={2} value={evidenceSummary} onChange={(e) => setEvidenceSummary(e.target.value)} placeholder="描述你在下游系统看到的事实" /></Field>
                      <Field label="详情 JSON"><textarea className="mono-textarea" rows={3} value={evidenceDetails} onChange={(e) => setEvidenceDetails(e.target.value)} /></Field>
                      <button
                        type="button"
                        className="secondary-button"
                        disabled={busy || !evidenceSource.trim() || evidenceSummary.trim().length < 3}
                        onClick={() => void addRecoveryEvidence()}
                      >
                        追加调查记录
                      </button>
                    </div>

                    <div className="recovery-decisions">
                      <h3>核实结果与恢复决策</h3>
                      <p>当前操作基于版本 v{selectedRecovery.version}；若发生并发更新，服务端将返回 409 拒绝过期裁决。</p>
                      <div className="runtime-actions">
                        <button type="button" className="primary-button compact" disabled={busy} onClick={() => requestRecoveryDecision("confirmed_succeeded")}>确认已成功</button>
                        <button type="button" className="secondary-button compact" disabled={busy} onClick={() => requestRecoveryDecision("confirmed_not_executed")}>确认未执行，重新排队</button>
                        <button type="button" className="subtle-danger" disabled={busy} onClick={() => requestRecoveryDecision("inconclusive")}>仍不确定，继续调查</button>
                      </div>
                    </div>
                  </div>
                )}
              </div>
            )}
          </section>
        )}

        <footer className="footer-note">OrgOS · 所有运行状态、预算与恢复裁决均由服务端策略与审计链权威控制</footer>
      </main>
      <SideDrawer
        open={governanceOpen}
        onClose={closeGovernanceDrawer}
        size="md"
        eyebrow="RUNTIME GOVERNANCE"
        title="预算与运行治理"
        subtitle="预算、并发上限与紧急暂停由服务端策略执行。缺少 Token 定价时不允许启用月度预算。"
        badge={policy?.paused ? <StatusBadge status="paused" label="已暂停" /> : <StatusBadge status="active" label="运行中" />}
        busy={busy}
        footer={
          <>
            <button type="button" className="secondary-button" disabled={busy} onClick={closeGovernanceDrawer}>取消</button>
            <button type="button" className="primary-button" disabled={busy} onClick={() => void savePolicy()}>
              {busy ? "保存中…" : "保存治理策略"}
            </button>
          </>
        }
      >
        <Notices error={governanceError} onClearError={() => setGovernanceError("")} />

        <section className="drawer-section">
          <h3>本月资源使用</h3>
          <div className="usage-number">{money(usage?.total_cost_micros)}</div>
          <div className="usage-caption">已计价成本 · USD（1 USD = 1,000,000 micros）</div>
          <div className="usage-split">
            <div><strong>{(usage?.input_tokens || 0).toLocaleString()}</strong><small>输入 Token</small></div>
            <div><strong>{(usage?.output_tokens || 0).toLocaleString()}</strong><small>输出 Token</small></div>
          </div>
          <div className="usage-split">
            <div><strong>{usage?.active_runs || 0}</strong><small>活跃运行</small></div>
            <div><strong>{usage?.unpriced_runs || 0}</strong><small>未计价运行</small></div>
          </div>
        </section>

        <section className="drawer-section">
          <h3>组织运行策略</h3>
          <div className="drawer-form-grid">
            <Field label="月度预算（USD，可留空）">
              <input type="number" min="0" step="0.01" value={monthly} onChange={(e) => setMonthly(e.target.value)} placeholder="例如 100.00" />
            </Field>
            <Field label="单次运行成本上限（USD，可留空）">
              <input type="number" min="0" step="0.01" value={perRun} onChange={(e) => setPerRun(e.target.value)} placeholder="例如 5.00" />
            </Field>
            <Field label="组织最大活跃运行数">
              <input type="number" min="1" max="100" value={maxActive} onChange={(e) => setMaxActive(e.target.value)} />
            </Field>
            <Field label={paused ? "暂停原因（暂停时必填）" : "暂停原因"}>
              <input maxLength={2000} value={pauseReason} onChange={(e) => setPauseReason(e.target.value)} placeholder="记录暂停组织执行的原因" />
            </Field>
            <label className="runtime-toggle">
              <input type="checkbox" checked={paused} onChange={(e) => setPaused(e.target.checked)} />
              <span>
                <strong>暂停组织 Agent 执行</strong>
                <small>暂停后不能创建或领取新执行，已经运行中的 Provider 请求不会被强制中断。</small>
              </span>
            </label>
          </div>
        </section>

        <section className="drawer-section">
          <h3>计量配置说明</h3>
          <div className="runtime-config">
            <code>AGENT_RUNTIME_INPUT_PRICE_PER_1M_MICROS</code>
            <span>每 100 万输入 Token 的微美元价格</span>
            <code>AGENT_RUNTIME_OUTPUT_PRICE_PER_1M_MICROS</code>
            <span>每 100 万输出 Token 的微美元价格</span>
          </div>
          <p className="runtime-note">
            若启用月度预算，必须同时设置单次运行成本上限和两项 Token 单价。历史未计价运行会阻止继续使用月度预算，直到人工核对账单。
          </p>
        </section>
      </SideDrawer>
      {dialog}
    </WorkbenchShell>
  );
}
