"use client";

import { apiFetch, formatApiError } from "../../lib/api";
import { Icon } from "../../components/icon";
import { OrganizationSwitcher } from "../../components/organization-switcher";
import { WorkbenchShell } from "../../components/workbench-shell";
import Link from "next/link";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

type Org = { id: string; name: string };
type Agent = { id: string; display_name: string; provider?: string | null; model?: string | null };
type Task = { id: string; title: string; status: string; owner_agent_id?: string | null; risk_level: string };
type Run = {
  id: string; task_id: string; agent_id: string; status: string; risk_level: string;
  attempt_count: number; max_attempts: number; input_tokens: number; output_tokens: number;
  total_cost_micros: number | null; cost_status: string; error_code?: string | null;
  error_message?: string | null; approved_by?: string | null; approval_reason?: string | null;
  cancel_requested_at?: string | null; created_at: string; started_at?: string | null; completed_at?: string | null;
};
type Event = { id: string; event_type: string; payload: Record<string, unknown>; occurred_at: string };
type Deliverable = { id: string; kind: string; title: string; content: string; content_hash: string; created_at: string };
type ToolCall = {
  id: string; tool_code: string; tool_version: string; status: string; risk_level: string;
  requires_approval: boolean; input_json: Record<string, unknown>; input_hash: string;
  result_json: Record<string, unknown> | null; output_hash: string | null;
  error_code: string | null; error_message: string | null; approved_by: string | null;
  approved_at: string | null; approval_expires_at: string | null; approval_reason: string | null;
  created_at: string; started_at: string | null; completed_at: string | null;
};
type ToolAuditEvent = {
  id: string; actor_type: string; actor_id: string; action: string;
  payload: Record<string, unknown>; occurred_at: string;
};
type Policy = {
  organization_id: string; monthly_budget_micros: number | null; max_run_cost_micros: number | null;
  max_active_runs: number; paused: boolean; pause_reason: string | null;
};
type Usage = {
  currency: string; total_cost_micros: number; priced_cost_micros: number; unpriced_runs: number;
  input_tokens: number; output_tokens: number; active_runs: number; completed_runs: number; failed_runs: number;
  period_start: string; period_end: string;
};
type Tab = "overview" | "runs" | "governance";
const labels: Record<string,string> = {
  awaiting_approval:"待审批", queued:"排队中", running:"执行中", retry_wait:"等待重试",
  completed:"已完成", failed:"失败", unknown_outcome:"结果待核实", cancelled:"已取消", rejected:"已拒绝",
};
const riskLabels: Record<string,string> = { low:"低风险", medium:"中风险", high:"高风险", critical:"关键风险" };
const active = ["awaiting_approval","queued","running","retry_wait"];
async function api<T>(path:string, init?:RequestInit):Promise<T> {
  const res = await apiFetch(`/api/orgos/api/v1${path}`, {
    ...init, headers:{"Content-Type":"application/json",...(init?.headers||{})}, cache:"no-store",
  });
  const body = await res.json().catch(()=>({}));
  if (!res.ok) throw new Error(formatApiError(body.detail, res.status));
  return body as T;
}
function money(micros:number | null | undefined) {
  return micros === null || micros === undefined ? "未计价" : `$${(micros/1_000_000).toFixed(4)}`;
}
function date(value?:string | null) {
  return value ? new Date(value).toLocaleString() : "尚未发生";
}
function dollars(value:number | null) {
  return value === null ? "" : (value/1_000_000).toFixed(2);
}

export default function ExecutionConsole() {
  const [requestedTaskId,setRequestedTaskId] = useState("");
  const [requestedOrgId,setRequestedOrgId] = useState("");
  const [requestedRunId,setRequestedRunId] = useState("");
  const [returnTo,setReturnTo] = useState("/tasks");
  const [paramsReady,setParamsReady] = useState(false);
  const initializedTaskView = useRef(false);
  useEffect(()=>{const params=new URLSearchParams(window.location.search);setRequestedTaskId(params.get("taskId")||"");setRequestedOrgId(params.get("orgId")||"");setRequestedRunId(params.get("runId")||"");const requestedReturn=params.get("returnTo")||"/tasks";setReturnTo(requestedReturn==="/tasks"||requestedReturn.startsWith("/tasks?")?requestedReturn:"/tasks");setParamsReady(true)},[]);
  const [orgs,setOrgs] = useState<Org[]>([]);
  const [orgId,setOrgId] = useState("");
  const [agents,setAgents] = useState<Agent[]>([]);
  const [tasks,setTasks] = useState<Task[]>([]);
  const [runs,setRuns] = useState<Run[]>([]);
  const [policy,setPolicy] = useState<Policy | null>(null);
  const [usage,setUsage] = useState<Usage | null>(null);
  const [selected,setSelected] = useState("");
  const [events,setEvents] = useState<Event[]>([]);
  const [deliverables,setDeliverables] = useState<Deliverable[]>([]);
  const [toolCalls,setToolCalls] = useState<ToolCall[]>([]);
  const [toolAudits,setToolAudits] = useState<Record<string,ToolAuditEvent[]>>({});
  const [tab,setTab] = useState<Tab>("overview");
  const [loading,setLoading] = useState(true);
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState("");
  const [notice,setNotice] = useState("");
  const [monthly,setMonthly] = useState("");
  const [perRun,setPerRun] = useState("");
  const [maxActive,setMaxActive] = useState("5");
  const [paused,setPaused] = useState(false);
  const [pauseReason,setPauseReason] = useState("");
  const [taskContextMissing,setTaskContextMissing] = useState(false);

  const refresh = useCallback(async (id:string) => {
    if (!id) return;
    const root = `/organizations/${id}`;
    const [a,t,r,p,u] = await Promise.all([
      api<Agent[]>(`${root}/agents`), api<Task[]>(`${root}/tasks`),
      api<Run[]>(`${root}/execution-runs?limit=200`),
      api<Policy>(`${root}/runtime-policy`), api<Usage>(`${root}/runtime-usage`),
    ]);
    setAgents(a); setTasks(t); setRuns(r); setPolicy(p); setUsage(u);
    setMonthly(dollars(p.monthly_budget_micros)); setPerRun(dollars(p.max_run_cost_micros));
    setMaxActive(String(p.max_active_runs)); setPaused(p.paused); setPauseReason(p.pause_reason || "");
    if (selected && !r.some(x=>x.id===selected)) setSelected("");
  },[selected]);

  useEffect(()=>{
    if(!paramsReady)return;
    let live=true;
    api<Org[]>("/organizations").then(rows=>{
      if (!live) return;
      setOrgs(rows); setOrgId(rows.find(row=>row.id===requestedOrgId)?.id || rows[0]?.id || "");
    }).catch(e=>{if(live)setError(e.message)}).finally(()=>{if(live)setLoading(false)});
    return ()=>{live=false};
  },[paramsReady,requestedOrgId]);
  useEffect(()=>{
    if(!orgId)return;
    let live=true;
    const load=()=>refresh(orgId).catch(e=>{if(live)setError(e.message)});
    void load();
    const timer=window.setInterval(load,10000);
    return ()=>{live=false;window.clearInterval(timer)};
  },[orgId,refresh]);
  useEffect(()=>{
    if(!orgId||!selected){setEvents([]);setDeliverables([]);setToolCalls([]);setToolAudits({});return}
    let live=true;
    Promise.all([
      api<Event[]>(`/organizations/${orgId}/execution-runs/${selected}/events`),
      api<Deliverable[]>(`/organizations/${orgId}/execution-runs/${selected}/deliverables`),
      api<ToolCall[]>(`/organizations/${orgId}/execution-runs/${selected}/tool-calls`),
    ]).then(async ([e,d,calls])=>{
      if(!live)return;
      setEvents(e);setDeliverables(d);setToolCalls(calls);
      const auditRows=await Promise.all(calls.map(async call=>[
        call.id,
        await api<ToolAuditEvent[]>(`/organizations/${orgId}/execution-runs/${selected}/tool-calls/${call.id}/audit-events`),
      ] as const));
      if(live)setToolAudits(Object.fromEntries(auditRows));
    }).catch(e=>{if(live)setError(e.message)});
    return ()=>{live=false};
  },[orgId,selected,runs]);

  useEffect(()=>{
    if(!requestedTaskId || !tasks.some(task=>task.id===requestedTaskId)) return;
    if(!initializedTaskView.current){setTab("runs");initializedTaskView.current=true}
    const matching=runs.filter(run=>run.task_id===requestedTaskId).sort((a,b)=>(Date.parse(b.created_at)||0)-(Date.parse(a.created_at)||0));
    if(matching.length){const requested=matching.find(run=>run.id===requestedRunId);setSelected(current=>requested?.id || (current && runs.some(run=>run.id===current && run.task_id===requestedTaskId) ? current : matching[0].id));if(requested)setRequestedRunId("");setTaskContextMissing(false)}else{setSelected("");setTaskContextMissing(true)}
  },[requestedTaskId,requestedRunId,tasks,runs]);
  const requestedTask=tasks.find(task=>task.id===requestedTaskId)||null;
  const agentMap=useMemo(()=>new Map(agents.map(a=>[a.id,a.display_name])),[agents]);
  const taskMap=useMemo(()=>new Map(tasks.map(t=>[t.id,t.title])),[tasks]);
  const selectedRun=runs.find(r=>r.id===selected);
  const pending=runs.filter(r=>r.status==="awaiting_approval");
  const running=runs.filter(r=>r.status==="running").length;
  const failed=runs.filter(r=>r.status==="failed").length;
  const readyTasks=tasks.filter(t=>t.status==="ready"&&t.owner_agent_id);
  const unassignedTasks=tasks.filter(t=>t.status==="ready"&&!t.owner_agent_id);

  async function act(fn:()=>Promise<void>,message:string) {
    setBusy(true);setError("");setNotice("");
    try{await fn();setNotice(message);await refresh(orgId)}
    catch(e){setError(e instanceof Error?e.message:"操作失败")}
    finally{setBusy(false)}
  }
  async function createRun(task:Task) {
    await act(async()=>{
      const run=await api<Run>(`/organizations/${orgId}/tasks/${task.id}/execution-runs`,{
        method:"POST",body:JSON.stringify({idempotency_key:crypto.randomUUID()}),
      });
      setSelected(run.id);setTaskContextMissing(false);setTab("runs");
    },"执行已创建");
  }
  async function approve(run:Run,approved:boolean) {
    const reason=window.prompt(approved?"填写审批理由":"填写拒绝原因","");
    if(!reason||reason.trim().length<3)return;
    await act(async()=>{
      await api(`/organizations/${orgId}/tasks/${run.task_id}/execution-runs/${run.id}/approval`,{
        method:"POST",body:JSON.stringify({approved,reason}),
      });
    },approved?"已批准执行":"已拒绝执行");
  }
  async function cancel(run:Run) {
    const reason=window.prompt("填写取消原因","人工暂停任务");
    if(!reason||reason.trim().length<3)return;
    await act(async()=>{
      await api(`/organizations/${orgId}/execution-runs/${run.id}/cancel`,{
        method:"POST",body:JSON.stringify({reason}),
      });
    },"取消请求已提交");
  }
  async function retry(run:Run) {
    const reason=window.prompt("填写重试原因","修复问题后人工重试");
    if(!reason||reason.trim().length<3)return;
    await act(async()=>{
      const updated=await api<Run>(`/organizations/${orgId}/execution-runs/${run.id}/retry`,{
        method:"POST",body:JSON.stringify({reason}),
      });
      setSelected(updated.id);
    },"已重新提交执行");
  }
  async function savePolicy() {
    await act(async()=>{
      const monthlyValue=monthly.trim()?Math.round(Number(monthly)*1_000_000):null;
      const runValue=perRun.trim()?Math.round(Number(perRun)*1_000_000):null;
      if(monthlyValue!==null&&runValue===null)throw new Error("启用月度预算时必须设置单次运行成本上限");
      if(monthlyValue!==null&&runValue!==null&&runValue>monthlyValue)throw new Error("单次运行上限不能大于月度预算");
      if(!Number.isFinite(Number(maxActive))||Number(maxActive)<1)throw new Error("最大并发数必须大于 0");
      await api(`/organizations/${orgId}/runtime-policy`,{
        method:"PUT",body:JSON.stringify({
          monthly_budget_micros:monthlyValue,max_run_cost_micros:runValue,
          max_active_runs:Number(maxActive),paused,pause_reason:paused?(pauseReason||"Operator paused runtime") : null,
        }),
      });
    },"治理策略已保存");
  }

  if(loading)return <main className="loading">正在加载执行控制台…</main>;
  if(!orgs.length)return <main className="onboarding"><img src="/orgos-logo.png" alt="OrgOS" className="onboarding-logo" /><h1>请先创建公司</h1><a href="/">返回 OrgOS</a></main>;
  return <WorkbenchShell activePath="/execution" headerActions={<button type="button" className="icon-button" title="刷新数据" aria-label="刷新数据" onClick={()=>refresh(orgId)}><Icon name="refresh" size={15} /></button>} workspaceSwitcher={<OrganizationSwitcher organizations={orgs} value={orgId} onChange={(nextId)=>{setOrgId(nextId);setSelected("")}} ariaLabel="切换公司" />}>
      <div className="content"><div className="workbench-subnav">{([{id:"overview",label:"运行总览"},{id:"runs",label:"执行中心"},{id:"governance",label:"预算与治理"}] as const).map(item=><button key={item.id} className={tab===item.id?"active":""} onClick={()=>setTab(item.id)}>{item.label}</button>)}{requestedTaskId&&<Link className="text-button" href={returnTo}>← 返回任务工作台</Link>}</div>
        {error&&<div className="alert error">{error}<button onClick={()=>setError("")}>×</button></div>}
        {notice&&<div className="alert success">{notice}<button onClick={()=>setNotice("")}>×</button></div>}
        {tab==="overview"&&<>
          <div className="section-title"><div><div className="eyebrow">EXECUTION CONTROL PLANE</div><h1>Agent 执行总览</h1><p>从运行状态、风险审批到资源消耗，掌握公司的执行健康度。</p></div><button className="primary-button compact" onClick={()=>setTab("runs")}>进入执行中心 →</button></div>
          <div className="metric-grid">
            <div className="metric-card"><span>执行中</span><strong>{running}</strong><small>当前正在运行的 Agent</small></div>
            <div className="metric-card"><span>等待审批</span><strong>{pending.length}</strong><small>高风险任务需人工决策</small></div>
            <div className="metric-card"><span>本月已计价成本</span><strong>{money(usage?.priced_cost_micros)}</strong><small>{usage?.unpriced_runs||0} 次未计价运行</small></div>
            <div className="metric-card"><span>失败运行</span><strong>{failed}</strong><small>{usage?.completed_runs||0} 次已完成</small></div>
          </div>
          {policy?.paused&&<div className="runtime-banner danger"><strong>组织执行已暂停</strong><span>{policy.pause_reason||"管理员暂停了 Agent 执行"}</span></div>}
          {pending.length>0&&<section className="panel-card"><div className="panel-heading"><div><h2>待人工审批</h2><p>审批绑定当前任务与 Agent 执行范围</p></div><button className="text-button" onClick={()=>setTab("runs")}>查看全部 →</button></div>
            {pending.slice(0,5).map(run=><div className="runtime-list-row" key={run.id}><div className="grow"><strong>{taskMap.get(run.task_id)||"任务"}</strong><small>{agentMap.get(run.agent_id)||"Agent"} · {riskLabels[run.risk_level]||run.risk_level} · {date(run.created_at)}</small></div><button disabled={busy} onClick={()=>approve(run,true)}>批准</button><button className="subtle-danger" disabled={busy} onClick={()=>approve(run,false)}>拒绝</button></div>)}
          </section>}
          <div className="runtime-columns">
            <section className="panel-card"><div className="panel-heading"><div><h2>最近执行</h2><p>运行状态自动刷新，每 10 秒同步</p></div><button className="text-button" onClick={()=>setTab("runs")}>全部运行 →</button></div>
              {runs.slice(0,8).map(run=><button className="runtime-run-card" key={run.id} onClick={()=>{setSelected(run.id);setTab("runs")}}><span className={`status-dot ${run.status}`}/><span className="grow"><strong>{taskMap.get(run.task_id)||"任务"}</strong><small>{agentMap.get(run.agent_id)||"Agent"} · {date(run.created_at)}</small></span><span className={`pill ${run.status}`}>{labels[run.status]||run.status}</span><b>{money(run.total_cost_micros)}</b></button>)}
              {!runs.length&&<div className="empty-state">还没有执行记录。先在任务分派工作台完成 Agent 分派。</div>}
            </section>
            <section className="panel-card"><div className="panel-heading"><div><h2>资源使用</h2><p>本月累计模型调用量</p></div></div>
              <div className="usage-number">{money(usage?.total_cost_micros)}</div><div className="usage-caption">已计价成本 · USD</div>
              <div className="usage-split"><div><strong>{(usage?.input_tokens||0).toLocaleString()}</strong><small>输入 Token</small></div><div><strong>{(usage?.output_tokens||0).toLocaleString()}</strong><small>输出 Token</small></div></div>
              <div className="usage-split"><div><strong>{usage?.active_runs||0}</strong><small>活跃运行</small></div><div><strong>{usage?.unpriced_runs||0}</strong><small>未计价运行</small></div></div>
            </section>
          </div>
          <section className="panel-card"><div className="panel-heading"><div><h2>可启动任务</h2><p>已分派 Agent 且处于 ready 状态的任务</p></div><span className="pill neutral">{readyTasks.length} 项</span></div>
            {readyTasks.slice(0,6).map(task=><div className="runtime-list-row" key={task.id}><div className="grow"><strong>{task.title}</strong><small>{agentMap.get(task.owner_agent_id||"")||"Agent"} · {riskLabels[task.risk_level]||task.risk_level}</small></div><button className="primary-button compact" disabled={busy||policy?.paused} onClick={()=>createRun(task)}>创建执行</button></div>)}
            {unassignedTasks.length>0&&<p className="runtime-note">{unassignedTasks.length} 项待执行任务尚未分派 Agent，请先完成任务分派。</p>}
          </section>
        </>}
        {tab==="runs"&&<>
          {requestedTaskId&&<section className="panel-card task-context-panel"><div className="panel-heading"><div><div className="eyebrow">TASK CONTEXT</div><h2>{requestedTask?.title || "任务上下文"}</h2><p>{requestedTask ? `任务状态：${requestedTask.status} · ${requestedTask.id}` : "任务未在当前组织中找到，或当前账号无权访问。"}</p></div><span className="pill neutral">{selectedRun ? (labels[selectedRun.status]||selectedRun.status) : "尚无运行记录"}</span></div>{requestedTask&&taskContextMissing&&<div className="runtime-banner"><strong>该任务尚无执行记录</strong><span>{requestedTask.status==="ready"&&requestedTask.owner_agent_id ? "任务已分派，可以创建一次执行。创建后仍按服务端审批与运行策略执行。" : "当前任务尚不满足创建执行的条件。请先返回任务工作台或调度工作台处理任务状态与负责人。"}</span>{requestedTask.status==="ready"&&requestedTask.owner_agent_id&&<button className="primary-button compact" disabled={busy||policy?.paused} onClick={()=>createRun(requestedTask)}>创建执行</button>}</div>}</section>}
          <div className="section-title"><div><div className="eyebrow">RUN INSPECTOR</div><h1>执行中心</h1><p>检查每次执行的状态、审批、事件、成本和交付物，并在必要时人工干预。</p></div><button className="text-button" onClick={()=>refresh(orgId)}>↻ 刷新</button></div>
          <div className="runtime-inspector">
            <section className="panel-card run-list"><div className="panel-heading"><div><h2>运行列表</h2><p>{runs.length} 条记录</p></div></div>
              {runs.map(run=><button key={run.id} className={selected===run.id?"runtime-run-card selected":"runtime-run-card"} onClick={()=>setSelected(run.id)}><span className={`status-dot ${run.status}`}/><span className="grow"><strong>{taskMap.get(run.task_id)||"任务"}</strong><small>{agentMap.get(run.agent_id)||"Agent"} · {date(run.created_at)}</small></span><span className={`pill ${run.status}`}>{labels[run.status]||run.status}</span></button>)}
              {!runs.length&&<div className="empty-state">暂无运行。</div>}
            </section>
            <section className="panel-card run-detail">
              {selectedRun?<>
                <div className="panel-heading"><div><h2>{taskMap.get(selectedRun.task_id)||"任务执行"}</h2><p>{selectedRun.id}</p></div><span className={`pill ${selectedRun.status}`}>{labels[selectedRun.status]||selectedRun.status}</span></div>
                <div className="run-facts"><div><small>Agent</small><strong>{agentMap.get(selectedRun.agent_id)||selectedRun.agent_id}</strong></div><div><small>风险</small><strong>{riskLabels[selectedRun.risk_level]||selectedRun.risk_level}</strong></div><div><small>尝试次数</small><strong>{selectedRun.attempt_count}/{selectedRun.max_attempts}</strong></div><div><small>成本</small><strong>{money(selectedRun.total_cost_micros)}</strong></div><div><small>输入 Token</small><strong>{selectedRun.input_tokens}</strong></div><div><small>输出 Token</small><strong>{selectedRun.output_tokens}</strong></div></div>
                {selectedRun.error_message&&<div className="runtime-banner danger"><strong>{selectedRun.error_code||"执行失败"}</strong><span>{selectedRun.error_message}</span></div>}
                {selectedRun.approval_reason&&<div className="runtime-banner"><strong>审批记录 · {selectedRun.approved_by}</strong><span>{selectedRun.approval_reason}</span></div>}
                <div className="runtime-actions">
                  {selectedRun.status==="awaiting_approval"&&<><button className="primary-button compact" disabled={busy} onClick={()=>approve(selectedRun,true)}>批准执行</button><button className="subtle-danger" disabled={busy} onClick={()=>approve(selectedRun,false)}>拒绝</button></>}
                  {active.includes(selectedRun.status)&&!selectedRun.cancel_requested_at&&<button className="subtle-danger" disabled={busy} onClick={()=>cancel(selectedRun)}>请求取消</button>}
                  {selectedRun.cancel_requested_at&&<span className="pill neutral">已请求取消</span>}
                  {["failed","cancelled"].includes(selectedRun.status)&&<button className="primary-button compact" disabled={busy||policy?.paused} onClick={()=>retry(selectedRun)}>人工重试</button>}
                </div>
                <div className="runtime-section provider-timeline">
                  <h3>Provider Turn 时间线</h3>
                  {events.filter(event=>event.event_type==="provider.turn").map((event,index)=>{
                    const turn=event.payload;
                    const attemptTurnIndex=events.filter(item=>
                      item.event_type==="provider.turn"&&item.payload.attempt===turn.attempt
                    ).findIndex(item=>item.id===event.id)+1;
                    const providerStarted=events.find(item=>
                      item.event_type==="provider.started"&&
                      item.payload.attempt===turn.attempt&&
                      item.payload.turn===attemptTurnIndex
                    );
                    const providerDuration=providerStarted
                      ? Math.max(0,new Date(event.occurred_at).getTime()-new Date(providerStarted.occurred_at).getTime())
                      : null;
                    const linkedTool=turn.tool_call_count?toolCalls.filter(call=>call.created_at>=event.occurred_at).sort((a,b)=>a.created_at.localeCompare(b.created_at))[0]:undefined;
                    const duration=linkedTool?.started_at&&linkedTool?.completed_at
                      ? Math.max(0,new Date(linkedTool.completed_at).getTime()-new Date(linkedTool.started_at).getTime())
                      : null;
                    return <article className="provider-turn-card" key={event.id}>
                      <div className="provider-turn-head">
                        <strong>Turn {index+1}</strong>
                        <span className="pill neutral">{String(turn.finish_reason||"unknown")}</span>
                        <small>{date(event.occurred_at)}</small>
                      </div>
                      <div className="provider-turn-metrics">
                        <span>输入 {String(turn.input_tokens??"未知")} tokens</span>
                        <span>输出 {String(turn.output_tokens??"未知")} tokens</span>
                        <span>成本 {turn.cost_micros===null||turn.cost_micros===undefined?"未计价":money(Number(turn.cost_micros))}</span>
                        <span>模型耗时 {providerDuration===null?"未知":providerDuration<1000?`${providerDuration} ms`:`${(providerDuration/1000).toFixed(2)} s`}</span>
                      </div>
                      {linkedTool&&<div className="provider-tool-card">
                        <div className="provider-turn-head">
                          <strong>模型调用 · {linkedTool.tool_code}</strong>
                          <span className={`pill ${linkedTool.status}`}>{labels[linkedTool.status]||linkedTool.status}</span>
                        </div>
                        <div className="provider-tool-grid">
                          <div><small>参数</small><pre>{JSON.stringify(linkedTool.input_json,null,2)}</pre></div>
                          <div><small>审批</small><p>{linkedTool.requires_approval
                            ? `${linkedTool.approved_by||"待审批"} · ${linkedTool.approval_reason||"暂无审批理由"}`
                            : "无需人工审批"}</p>
                            {linkedTool.approved_at&&<small>审批时间：{date(linkedTool.approved_at)}</small>}
                          </div>
                          <div><small>执行结果</small><pre>{JSON.stringify(linkedTool.result_json??{error:linkedTool.error_code,message:linkedTool.error_message},null,2)}</pre></div>
                          <div><small>执行耗时</small><strong>{duration===null?"尚未完成":duration<1000?`${duration} ms`:`${(duration/1000).toFixed(2)} s`}</strong></div>
                        </div>
                        <div className="provider-hashes">
                          <span>Input SHA256 <code>{linkedTool.input_hash}</code></span>
                          <span>Output SHA256 <code>{linkedTool.output_hash||"尚无输出"}</code></span>
                        </div>
                        <details className="provider-audit">
                          <summary>审计事件（{(toolAudits[linkedTool.id]||[]).length}）</summary>
                          {(toolAudits[linkedTool.id]||[]).map(audit=><div className="provider-audit-row" key={audit.id}>
                            <strong>{audit.action}</strong><small>{audit.actor_type} · {audit.actor_id} · {date(audit.occurred_at)}</small>
                            <pre>{JSON.stringify(audit.payload,null,2)}</pre>
                          </div>)}
                          {!(toolAudits[linkedTool.id]||[]).length&&<p>暂无审计事件</p>}
                        </details>
                      </div>}
                    </article>;
                  })}
                  {!events.some(event=>event.event_type==="provider.turn")&&<div className="empty-state">尚无 Provider Turn。</div>}
                </div>
                <div className="runtime-section"><h3>执行事件</h3>{events.map(event=><div className="timeline-row" key={event.id}><span className="timeline-dot"/><div><strong>{event.event_type}</strong><small>{date(event.occurred_at)}</small>{Object.keys(event.payload).length>0&&<pre>{JSON.stringify(event.payload,null,2)}</pre>}</div></div>)}{!events.length&&<div className="empty-state">暂无事件。</div>}</div>
                <div className="runtime-section"><h3>交付物</h3>{deliverables.map(item=><article className="deliverable" key={item.id}><div className="deliverable-head"><strong>{item.title}</strong><small>SHA256 · {item.content_hash.slice(0,16)}…</small></div><pre>{item.content}</pre></article>)}{!deliverables.length&&<div className="empty-state">Agent 尚未提交交付物。</div>}</div>
              </>:<div className="empty-state">从左侧选择一条运行记录查看详情。</div>}
            </section>
          </div>
        </>}
        {tab==="governance"&&<>
          <div className="section-title"><div><div className="eyebrow">RUNTIME GOVERNANCE</div><h1>预算与运行治理</h1><p>预算和并发策略在服务端执行。缺少模型 Token 定价时，不允许启用预算上限。</p></div></div>
          <div className="runtime-banner"><strong>成本口径</strong><span>金额以 USD 计，数据库使用微美元（1 USD = 1,000,000 micros）。模型成本按供应商返回的 Token 用量和配置的单价计算。</span></div>
          <section className="panel-card form-card"><h2>组织运行策略</h2>
            <div className="goal-form">
              <label className="field"><span>月度预算（USD，可留空）</span><input type="number" min="0" step="0.01" value={monthly} onChange={e=>setMonthly(e.target.value)} placeholder="例如 100.00"/></label>
              <label className="field"><span>单次运行成本上限（USD，可留空）</span><input type="number" min="0" step="0.01" value={perRun} onChange={e=>setPerRun(e.target.value)} placeholder="例如 5.00"/></label>
              <label className="field"><span>组织最大活跃运行数</span><input type="number" min="1" max="100" value={maxActive} onChange={e=>setMaxActive(e.target.value)}/></label>
              <label className="field"><span>暂停原因</span><input value={pauseReason} onChange={e=>setPauseReason(e.target.value)} placeholder="可选，记录暂停原因"/></label>
              <label className="runtime-toggle"><input type="checkbox" checked={paused} onChange={e=>setPaused(e.target.checked)}/><span><strong>暂停组织 Agent 执行</strong><small>暂停后不能创建或领取新执行，已经运行中的 Provider 请求不会被强制中断。</small></span></label>
              <button className="primary-button" disabled={busy} onClick={savePolicy}>保存治理策略</button>
            </div>
          </section>
          <div className="metric-grid">
            <div className="metric-card"><span>月度预算</span><strong>{policy?.monthly_budget_micros===null||policy?.monthly_budget_micros===undefined?"未设置":money(policy.monthly_budget_micros)}</strong></div>
            <div className="metric-card"><span>单次上限</span><strong>{policy?.max_run_cost_micros===null||policy?.max_run_cost_micros===undefined?"未设置":money(policy.max_run_cost_micros)}</strong></div>
            <div className="metric-card"><span>最大并发</span><strong>{policy?.max_active_runs??5}</strong></div>
            <div className="metric-card"><span>本月未计价</span><strong>{usage?.unpriced_runs??0}</strong></div>
          </div>
          <section className="panel-card"><div className="panel-heading"><div><h2>计量配置说明</h2><p>定价配置由服务端环境变量管理，不允许 Agent 修改。</p></div></div>
            <div className="runtime-config"><code>AGENT_RUNTIME_INPUT_PRICE_PER_1M_MICROS</code><span>每 100 万输入 Token 的微美元价格</span><code>AGENT_RUNTIME_OUTPUT_PRICE_PER_1M_MICROS</code><span>每 100 万输出 Token 的微美元价格</span></div>
            <p className="runtime-note">若启用月度预算，必须同时设置单次运行成本上限和两项 Token 单价。供应商未返回 Token 用量时，本次运行会被标记失败且不会接受交付物；历史未计价运行会阻止继续使用月度预算，直到人工核对账单。</p>
          </section>
        </>}
      </div>
    </WorkbenchShell>;
}
