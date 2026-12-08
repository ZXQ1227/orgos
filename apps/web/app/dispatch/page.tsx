"use client";

import { apiFetch, formatApiError } from "../../lib/api";
import { Icon } from "../../components/icon";
import { OrganizationSwitcher } from "../../components/organization-switcher";
import { WorkbenchShell } from "../../components/workbench-shell";
import Link from "next/link";

import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";

type Org = { id: string; name: string };
type Role = { id: string; name: string; risk_ceiling: string };
type Agent = { id: string; display_name: string; role_id: string; provider?: string | null; model?: string | null; status: string; max_concurrency: number; dispatch_enabled: boolean };
type Capability = { id: string; code: string; proficiency: number; verified: boolean; status: string; evidence?: string | null };
type Requirement = { code: string; min_proficiency: number };
type Task = { id: string; title: string; description?: string | null; status: string; owner_role_id?: string | null; owner_agent_id?: string | null; acceptance_criteria: string[]; risk_level: string; required_capabilities: Requirement[] };
type Candidate = { agent_id: string; display_name: string; role_name: string; eligible: boolean; score: number; reasons: string[]; capability_score: number; capacity_score: number; active_load: number; max_concurrency: number; remaining_capacity: number; risk_ceiling: string; status: string; dispatch_enabled: boolean; capabilities: Array<{code:string; proficiency:number; verified:boolean; active:boolean}> };
type Proposal = { id: string; task_id: string; status: string; strategy_version: string; candidate_snapshot: Candidate[]; selected_agent_id?: string | null; decision_reason?: string | null };
type Tab = "overview" | "agents" | "tasks";
const riskLabel: Record<string,string> = { low:"低风险", medium:"中风险", high:"高风险", critical:"关键风险" };
const taskLabel: Record<string,string> = { backlog:"待分派", ready:"待执行", running:"执行中", review:"待验收", blocked:"受阻", done:"已完成", failed:"失败", cancelled:"已取消" };
const activeStatuses = ["backlog","ready","running","review","blocked"];
async function api<T>(path:string, init?:RequestInit):Promise<T> {
  const res = await apiFetch(`/api/orgos/api/v1${path}`, { ...init, headers:{"Content-Type":"application/json",...(init?.headers||{})} });
  const body = await res.json().catch(()=>({}));
  if (!res.ok) throw new Error(formatApiError(body.detail, res.status));
  return body as T;
}
function Field({label,children}:{label:string;children:React.ReactNode}) { return <label className="field"><span>{label}</span>{children}</label>; }
function scoreLabel(value:number) { return `${Math.round(value)}分`; }
function reasonLabel(reason:string) {
  if(reason.startsWith("missing_verified_capability:")) return `缺少已验证能力：${reason.split(":")[1]}`;
  if(reason.startsWith("matched_capabilities:")) return `能力匹配：${reason.split(":")[1]}`;
  if(reason.startsWith("available_capacity:")) return `剩余并发：${reason.split(":")[1]}`;
  const labels:Record<string,string> = {
    agent_not_available:"Agent 当前不可用",
    dispatch_disabled:"已关闭任务分派",
    role_mismatch:"岗位不匹配",
    capacity_exhausted:"并发容量已满",
    risk_ceiling_insufficient:"岗位风险上限不足"
  };
  return labels[reason]||reason;
}

export default function DispatchWorkspace() {
  const [requestedTaskId,setRequestedTaskId] = useState("");
  const [requestedOrgId,setRequestedOrgId] = useState("");
  const [returnTo,setReturnTo] = useState("/tasks");
  const [paramsReady,setParamsReady] = useState(false);
  useEffect(()=>{const params=new URLSearchParams(window.location.search);setRequestedTaskId(params.get("taskId")||"");setRequestedOrgId(params.get("orgId")||"");const requestedReturn=params.get("returnTo")||"/tasks";setReturnTo(requestedReturn==="/tasks"||requestedReturn.startsWith("/tasks?")?requestedReturn:"/tasks");setParamsReady(true)},[]);
  const [orgs,setOrgs] = useState<Org[]>([]);
  const [orgId,setOrgId] = useState("");
  const [roles,setRoles] = useState<Role[]>([]);
  const [agents,setAgents] = useState<Agent[]>([]);
  const [caps,setCaps] = useState<Record<string,Capability[]>>({});
  const [tasks,setTasks] = useState<Task[]>([]);
  const [tab,setTab] = useState<Tab>("overview");
  const [loading,setLoading] = useState(true);
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState("");
  const [notice,setNotice] = useState("");
  const [proposalByTask,setProposalByTask] = useState<Record<string,Proposal>>({});
  const [proposalLoadedFor,setProposalLoadedFor] = useState("");
  const [selectedByProposal,setSelectedByProposal] = useState<Record<string,string>>({});
  const [reasonByProposal,setReasonByProposal] = useState<Record<string,string>>({});
  const [expandedTask,setExpandedTask] = useState("");
  const [capAgent,setCapAgent] = useState("");
  const [capCode,setCapCode] = useState("");
  const [capLevel,setCapLevel] = useState("3");
  const [capEvidence,setCapEvidence] = useState("");
  const [taskTitle,setTaskTitle] = useState("");
  const [taskDescription,setTaskDescription] = useState("");
  const [taskRole,setTaskRole] = useState("");
  const [taskRisk,setTaskRisk] = useState("low");
  const [taskCaps,setTaskCaps] = useState("research.synthesis:3");
  const [taskAcceptance,setTaskAcceptance] = useState("");

  const refresh = useCallback(async (id:string) => {
    if (!id) return;
    const root = `/organizations/${id}`;
    const [r,a,t] = await Promise.all([
      api<Role[]>(`${root}/roles`), api<Agent[]>(`${root}/agents`), api<Task[]>(`${root}/tasks`)
    ]);
    const capabilityPairs = await Promise.all(a.map(async agent => {
      const rows = await api<Capability[]>(`${root}/agents/${agent.id}/capabilities`);
      return [agent.id,rows] as const;
    }));
    setRoles(r); setAgents(a); setTasks(t); setCaps(Object.fromEntries(capabilityPairs));
  },[]);
  useEffect(()=>{
    if(!paramsReady)return;
    let live=true;
    api<Org[]>("/organizations").then(rows=>{
      if(!live)return; setOrgs(rows); setOrgId(rows.find(row=>row.id===requestedOrgId)?.id || rows[0]?.id || "");
    }).catch(e=>{if(live)setError(e.message)}).finally(()=>{if(live)setLoading(false)});
    return ()=>{live=false};
  },[paramsReady,requestedOrgId]);
  useEffect(()=>{
    if(!orgId)return; let live=true;
    refresh(orgId).catch(e=>{if(live)setError(e.message)});
    return ()=>{live=false};
  },[orgId,refresh]);

  useEffect(()=>{if(requestedTaskId && tasks.some(task=>task.id===requestedTaskId)){setTab("tasks");setExpandedTask(requestedTaskId)}},[requestedTaskId,tasks]);
  useEffect(()=>{
    const proposalKey = `${orgId}:${requestedTaskId}`;
    if(!requestedTaskId || !orgId || proposalLoadedFor===proposalKey || !tasks.some(task=>task.id===requestedTaskId)) return;
    let live=true;
    setProposalLoadedFor(proposalKey);
    api<Proposal | null>(`/organizations/${orgId}/dispatch/tasks/${requestedTaskId}/recommendation`)
      .then(proposal=>{
        if(!live || !proposal) return;
        setProposalByTask(prev=>({...prev,[requestedTaskId]:proposal}));
        const first=proposal.candidate_snapshot.find(candidate=>candidate.eligible);
        if(first)setSelectedByProposal(prev=>({...prev,[proposal.id]:first.agent_id}));
        setExpandedTask(requestedTaskId);
      })
      .catch(cause=>{if(live)setError(cause instanceof Error?cause.message:"读取历史分派建议失败")});
    return ()=>{live=false};
  },[requestedTaskId,orgId,tasks,proposalLoadedFor]);
  const requestedTask = tasks.find(task=>task.id===requestedTaskId);
  const roleMap = useMemo(()=>new Map(roles.map(x=>[x.id,x])),[roles]);
  const agentMap = useMemo(()=>new Map(agents.map(x=>[x.id,x])),[agents]);
  const loadByAgent = useMemo(()=>{
    const map:Record<string,number>={};
    tasks.filter(t=>activeStatuses.includes(t.status)&&t.owner_agent_id).forEach(t=>{const id=t.owner_agent_id!;map[id]=(map[id]||0)+1});
    return map;
  },[tasks]);
  const unassigned = tasks.filter(t=>!t.owner_agent_id&&["backlog","ready"].includes(t.status));
  const active = tasks.filter(t=>activeStatuses.includes(t.status)).length;
  const done = tasks.filter(t=>t.status==="done").length;
  const dispatchable = agents.filter(a=>a.dispatch_enabled&&["configured","active"].includes(a.status)).length;

  async function act(fn:()=>Promise<void>, message:string) {
    setBusy(true);setError("");setNotice("");
    try { await fn(); setNotice(message); } catch(e) { setError(e instanceof Error?e.message:"操作失败"); }
    finally { setBusy(false); }
  }
  async function registerCapability(e:FormEvent<HTMLFormElement>) {
    e.preventDefault(); if(!capAgent)return;
    await act(async()=>{
      await api(`/organizations/${orgId}/agents/${capAgent}/capabilities`,{method:"POST",body:JSON.stringify({code:capCode.trim(),proficiency:Number(capLevel),evidence:capEvidence||null})});
      await refresh(orgId);setCapCode("");setCapLevel("3");setCapEvidence("");
    },"能力已登记，等待人工验证");
  }
  async function updateCapability(agentId:string,cap:Capability, patch:{proficiency:number;status:string;evidence:string|null}) {
    await act(async()=>{
      await api(`/organizations/${orgId}/agents/${agentId}/capabilities/${cap.id}`,{method:"PATCH",body:JSON.stringify(patch)});
      await refresh(orgId);
    },"能力信息已更新");
  }
  async function verifyCapability(agentId:string,cap:Capability,verified:boolean) {
    const reason=window.prompt(verified?"填写验证依据":"填写撤销验证的原因","");
    if(!reason||reason.trim().length<3)return;
    await act(async()=>{
      await api(`/organizations/${orgId}/agents/${agentId}/capabilities/${cap.id}/verification`,{method:"POST",body:JSON.stringify({verified,reason})});
      await refresh(orgId);
    },verified?"能力验证通过":"已撤销能力验证");
  }
  async function createTask(e:FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const required=taskCaps.split("\n").map(line=>line.trim()).filter(Boolean).map(line=>{
      const [code,level]=line.split(":").map(x=>x.trim());return {code,min_proficiency:Number(level||3)};
    });
    await act(async()=>{
      await api(`/organizations/${orgId}/tasks`,{method:"POST",body:JSON.stringify({
        title:taskTitle,description:taskDescription||null,goal_id:null,owner_role_id:taskRole||null,owner_agent_id:null,
        acceptance_criteria:taskAcceptance.split("\n").map(x=>x.trim()).filter(Boolean),
        risk_level:taskRisk,required_capabilities:required
      })});
      await refresh(orgId);setTaskTitle("");setTaskDescription("");setTaskRole("");setTaskRisk("low");setTaskCaps("");setTaskAcceptance("");
    },"任务已创建");
  }
  async function recommend(task:Task) {
    await act(async()=>{
      const proposal=await api<Proposal>(`/organizations/${orgId}/dispatch/recommendations`,{method:"POST",body:JSON.stringify({task_id:task.id})});
      setProposalByTask(prev=>({...prev,[task.id]:proposal}));
      const first=proposal.candidate_snapshot.find(c=>c.eligible);
      if(first)setSelectedByProposal(prev=>({...prev,[proposal.id]:first.agent_id}));
      setExpandedTask(task.id);
    }, "已生成候选分派方案");
  }
  async function confirm(proposal:Proposal) {
    const selected=selectedByProposal[proposal.id];
    if(!selected)return;
    await act(async()=>{
      await api(`/organizations/${orgId}/dispatch/recommendations/${proposal.id}/confirm`,{method:"POST",body:JSON.stringify({agent_id:selected,reason:reasonByProposal[proposal.id]||null})});
      setProposalByTask(prev=>{const next={...prev};delete next[proposal.task_id];return next});
      await refresh(orgId);
    },"任务分派已确认");
  }
  const nav: Array<{id:Tab;label:string;icon:string}> = [
    {id:"overview",label:"调度总览",icon:"◫"},{id:"agents",label:"Agent 能力",icon:"✳"},{id:"tasks",label:"任务分派",icon:"☷"}
  ];
  if(loading)return <main className="loading">正在加载调度工作台…</main>;
  if(!orgs.length)return <main className="onboarding"><img src="/orgos-logo.png" alt="OrgOS" className="onboarding-logo" /><h1>请先创建公司</h1><a href="/">返回 OrgOS</a></main>;
  return <WorkbenchShell activePath="/dispatch" headerActions={<button type="button" className="icon-button" title="刷新数据" aria-label="刷新数据" onClick={()=>refresh(orgId)}><Icon name="refresh" size={15} /></button>} workspaceSwitcher={<OrganizationSwitcher organizations={orgs} value={orgId} onChange={(nextId)=>{setOrgId(nextId);setProposalByTask({})}} ariaLabel="切换公司" />}>
      <div className="content"><div className="workbench-subnav">{nav.map(item=><button key={item.id} className={tab===item.id?"active":""} onClick={()=>setTab(item.id)}>{item.label}</button>)}{requestedTaskId&&<Link className="text-button" href={returnTo}>← 返回任务工作台</Link>}</div>
        {error&&<div className="alert error">{error}<button onClick={()=>setError("")}>×</button></div>}
        {notice&&<div className="alert success">{notice}<button onClick={()=>setNotice("")}>×</button></div>}
        {tab==="overview"&&<>
          <div className="section-title"><div><div className="eyebrow">COMPANY DISPATCH</div><h1>组织调度总览</h1><p>从 Agent 能力、任务负载到交付状态，查看公司的调度健康度。</p></div><button className="primary-button compact" onClick={()=>setTab("tasks")}>进入任务分派 →</button></div>
          <div className="metric-grid">
            <div className="metric-card"><span>Agent 总数</span><strong>{agents.length}</strong><small>{dispatchable} 个允许接收任务</small></div>
            <div className="metric-card"><span>活跃任务</span><strong>{active}</strong><small>{unassigned.length} 项等待分派</small></div>
            <div className="metric-card"><span>已完成任务</span><strong>{done}</strong><small>当前累计交付</small></div>
            <div className="metric-card"><span>平均负载率</span><strong>{agents.length?Math.round(agents.reduce((n,a)=>n+Math.min(1,(loadByAgent[a.id]||0)/Math.max(1,a.max_concurrency)),0)/agents.length*100):0}%</strong><small>按 Agent 并发容量计算</small></div>
          </div>
          <div className="dispatch-columns">
            <section className="panel-card"><div className="panel-heading"><div><h2>Agent 负载</h2><p>当前未结束任务 / 最大并发容量</p></div><button className="text-button" onClick={()=>setTab("agents")}>管理能力 →</button></div>
              {agents.length?agents.map(a=>{const load=loadByAgent[a.id]||0;const pct=Math.min(100,Math.round(load/Math.max(1,a.max_concurrency)*100));return <div className="load-row" key={a.id}><div className="load-head"><div><strong>{a.display_name}</strong><small>{roleMap.get(a.role_id)?.name||"未配置岗位"} · {a.status}</small></div><b>{load}/{a.max_concurrency}</b></div><div className="progress-track"><div style={{width:`${pct}%`}}/></div><div className="load-foot"><span>{(caps[a.id]||[]).filter(c=>c.verified&&c.status==="active").length} 项已验证能力</span><span>{a.dispatch_enabled?"允许分派":"已停用分派"}</span></div></div>}) : <div className="empty-state">尚未登记 Agent。</div>}
            </section>
            <section className="panel-card"><div className="panel-heading"><div><h2>任务状态分布</h2><p>按当前任务状态统计</p></div><button className="text-button" onClick={()=>setTab("tasks")}>查看任务 →</button></div>
              {Object.entries(taskLabel).map(([key,label])=>{const count=tasks.filter(t=>t.status===key).length;if(!count)return null;return <div className="distribution-row" key={key}><span>{label}</span><div className="distribution-track"><div style={{width:`${tasks.length?count/tasks.length*100:0}%`}}/></div><b>{count}</b></div>})}
              <div className="dispatch-callout"><strong>{unassigned.length} 项任务待分派</strong><span>只有通过能力、岗位、风险与容量检查的 Agent 才会进入可选名单。</span><button className="primary-button compact" onClick={()=>setTab("tasks")}>开始分派</button></div>
            </section>
          </div>
          <section className="panel-card"><div className="panel-heading"><div><h2>任务负责人分布</h2><p>当前负载按 Agent 归集，未分配任务单独列出</p></div></div>
            <div className="table-wrap"><table><thead><tr><th>Agent / 负责人</th><th>岗位</th><th>未结束任务</th><th>容量</th><th>负载状态</th></tr></thead><tbody>
              {agents.map(a=>{const n=loadByAgent[a.id]||0;return <tr key={a.id}><td><strong>{a.display_name}</strong></td><td>{roleMap.get(a.role_id)?.name||"—"}</td><td>{n}</td><td>{a.max_concurrency}</td><td><span className={`pill ${n>=a.max_concurrency?"blocked":"ready"}`}>{n>=a.max_concurrency?"已满":"可接任务"}</span></td></tr>})}
              <tr><td><strong>未分配</strong></td><td>—</td><td>{tasks.filter(t=>!t.owner_agent_id&&activeStatuses.includes(t.status)).length}</td><td>—</td><td><span className="pill neutral">待调度</span></td></tr>
            </tbody></table></div>
          </section>
        </>}
        {tab==="agents"&&<>
          <div className="section-title"><div><div className="eyebrow">AGENT CAPABILITY REGISTRY</div><h1>Agent 名册与能力</h1><p>能力登记只是声明，只有经过人工验证且仍然有效的能力才参与任务分派。</p></div></div>
          <section className="panel-card form-card"><h2>登记能力</h2>
            <form className="goal-form" onSubmit={registerCapability}>
              <Field label="Agent"><select required value={capAgent} onChange={e=>setCapAgent(e.target.value)}><option value="">选择 Agent</option>{agents.map(a=><option key={a.id} value={a.id}>{a.display_name}</option>)}</select></Field>
              <Field label="能力编码"><input required pattern="[a-z0-9_.-]+" value={capCode} onChange={e=>setCapCode(e.target.value)} placeholder="research.synthesis"/></Field>
              <Field label="熟练度（1～5）"><select value={capLevel} onChange={e=>setCapLevel(e.target.value)}>{[1,2,3,4,5].map(n=><option key={n} value={n}>{n} / 5</option>)}</select></Field>
              <Field label="证据或说明"><input value={capEvidence} onChange={e=>setCapEvidence(e.target.value)} placeholder="项目交付、评测记录或人工评估依据"/></Field>
              <button className="primary-button" disabled={busy||!agents.length}>＋ 登记能力</button>
            </form>
          </section>
          <div className="agent-grid">{agents.map(a=><article className="panel-card capability-agent-card" key={a.id}>
            <div className="agent-card-top"><div className="agent-avatar">✳</div><div className="agent-info"><h2>{a.display_name}</h2><p>{roleMap.get(a.role_id)?.name||"未配置岗位"} · 风险上限 {riskLabel[roleMap.get(a.role_id)?.risk_ceiling||"low"]}</p><span className="pill neutral">{a.status}</span></div><span className="agent-load-tag">{loadByAgent[a.id]||0}/{a.max_concurrency} 任务</span></div>
            <div className="capability-list">{(caps[a.id]||[]).length?(caps[a.id]||[]).map(cap=><div className="capability-row" key={cap.id}>
              <div className="capability-main"><strong>{cap.code}</strong><span className={cap.verified&&cap.status==="active"?"pill done":"pill review"}>{cap.verified&&cap.status==="active"?"已验证":"待验证"}</span><small>熟练度 {cap.proficiency}/5 · {cap.status==="active"?"有效":"已停用"}{cap.evidence? ` · ${cap.evidence}`:""}</small></div>
              <div className="capability-actions"><select aria-label="修改熟练度" value={cap.proficiency} onChange={e=>updateCapability(a.id,cap,{proficiency:Number(e.target.value),status:cap.status,evidence:cap.evidence||null})}>{[1,2,3,4,5].map(n=><option key={n} value={n}>{n}/5</option>)}</select><button disabled={busy} onClick={()=>verifyCapability(a.id,cap,!cap.verified)}>{cap.verified?"撤销验证":"验证能力"}</button><button disabled={busy} onClick={()=>updateCapability(a.id,cap,{proficiency:cap.proficiency,status:cap.status==="active"?"inactive":"active",evidence:cap.evidence||null})}>{cap.status==="active"?"停用":"启用"}</button></div>
            </div>):<div className="empty-state">尚未登记能力</div>}</div>
          </article>)}</div>
        </>}
        {tab==="tasks"&&<>
          {requestedTaskId&&<div className="runtime-banner"><strong>当前任务上下文</strong><span>{requestedTask ? `${requestedTask.title} · ${taskLabel[requestedTask.status]||requestedTask.status}` : "任务未在当前组织中找到，请确认组织和任务是否仍可访问。"}</span></div>}
          <div className="section-title"><div><div className="eyebrow">TASK DISPATCH</div><h1>任务中心与人工分派</h1><p>先定义任务的风险与能力要求，再查看候选 Agent 的资格、评分、淘汰原因和剩余容量。</p></div></div>
          <section className="panel-card form-card"><h2>创建待分派任务</h2><form className="goal-form" onSubmit={createTask}>
            <Field label="任务名称"><input required value={taskTitle} onChange={e=>setTaskTitle(e.target.value)} placeholder="例如：分析目标市场并形成研究报告"/></Field>
            <Field label="责任岗位（可选）"><select value={taskRole} onChange={e=>setTaskRole(e.target.value)}><option value="">由调度策略匹配</option>{roles.map(r=><option key={r.id} value={r.id}>{r.name} · 风险上限 {riskLabel[r.risk_ceiling]}</option>)}</select></Field>
            <Field label="风险等级"><select value={taskRisk} onChange={e=>setTaskRisk(e.target.value)}>{Object.entries(riskLabel).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></Field>
            <Field label="任务说明"><textarea rows={2} value={taskDescription} onChange={e=>setTaskDescription(e.target.value)} placeholder="任务背景、边界和预期交付"/></Field>
            <Field label="所需能力（每行 code:min_level）"><textarea rows={3} value={taskCaps} onChange={e=>setTaskCaps(e.target.value)} placeholder={"research.synthesis:3\ndata.analysis:4"} /></Field>
            <Field label="验收标准（每行一项）"><textarea required rows={3} value={taskAcceptance} onChange={e=>setTaskAcceptance(e.target.value)} placeholder={"交付研究报告\n结论附有可核验来源"}/></Field>
            <button className="primary-button" disabled={busy}>＋ 创建任务</button>
          </form></section>
          <section className="panel-card"><div className="panel-heading"><div><h2>待分派任务</h2><p>{unassigned.length} 项可生成分派建议</p></div></div>
            {unassigned.length?unassigned.map(task=><article className="dispatch-task" style={requestedTaskId===task.id?{border:"2px solid #8eae96",background:"#f5faf5"}:undefined} key={task.id}>
              <div className="dispatch-task-head"><div><strong>{task.title}</strong><p>{task.description||"暂无任务说明"}</p></div><span className={`pill risk-${task.risk_level}`}>{riskLabel[task.risk_level]||task.risk_level}</span></div>
              <div className="requirement-chips">{(task.required_capabilities||[]).length?(task.required_capabilities||[]).map(req=><span key={req.code}>{req.code} · ≥{req.min_proficiency}/5</span>):<span>未指定能力要求</span>}</div>
              {task.owner_role_id&&<small className="muted">限定岗位：{roleMap.get(task.owner_role_id)?.name||"岗位"}</small>}
              <div className="task-actions"><button disabled={busy} onClick={()=>recommend(task)}>生成候选分派</button></div>
              {expandedTask===task.id&&proposalByTask[task.id]&&<div className="proposal-panel">
                <div className="proposal-title"><div><strong>候选 Agent 排名</strong><small>策略 {proposalByTask[task.id].strategy_version} · 已保存候选快照</small></div><span className="pill neutral">{proposalByTask[task.id].status==="no_candidate"?"无合格候选":"等待人工确认"}</span></div>
                {proposalByTask[task.id].candidate_snapshot.map((c,index)=><div className={`candidate-row ${c.eligible?"eligible":"ineligible"}`} key={c.agent_id}>
                  <label className="candidate-pick"><input type="radio" name={proposalByTask[task.id].id} disabled={!c.eligible} checked={selectedByProposal[proposalByTask[task.id].id]===c.agent_id} onChange={()=>setSelectedByProposal(prev=>({...prev,[proposalByTask[task.id].id]:c.agent_id}))}/></label>
                  <div className="candidate-info"><div className="candidate-name"><strong>{index+1}. {c.display_name||agentMap.get(c.agent_id)?.display_name||"Agent"}</strong><span className={c.eligible?"pill done":"pill blocked"}>{c.eligible?"符合条件":"不符合条件"}</span></div>
                    <small>{c.role_name||"岗位"} · {c.status} · 风险上限 {riskLabel[c.risk_ceiling]||c.risk_ceiling}</small>
                    <div className="candidate-stats"><span>综合 {scoreLabel(c.score)}</span><span>能力 {Math.round(c.capability_score*100)}%</span><span>容量 {c.active_load}/{c.max_concurrency} · 剩余 {c.remaining_capacity}</span></div>
                    <div className="candidate-reasons">{c.reasons.map((reason,i)=><span key={i}>{reasonLabel(reason)}</span>)}</div>
                  </div>
                </div>)}
                {proposalByTask[task.id].candidate_snapshot.some(c=>c.eligible)&&<div className="confirm-box">
                  <Field label="选择理由（偏离第一推荐时必填）"><input value={reasonByProposal[proposalByTask[task.id].id]||""} onChange={e=>setReasonByProposal(prev=>({...prev,[proposalByTask[task.id].id]:e.target.value}))} placeholder="说明为什么选择该 Agent"/></Field>
                  <button className="primary-button" disabled={busy||!selectedByProposal[proposalByTask[task.id].id]|| (selectedByProposal[proposalByTask[task.id].id]!==proposalByTask[task.id].candidate_snapshot.find(c=>c.eligible)?.agent_id&&!(reasonByProposal[proposalByTask[task.id].id]||"").trim())} onClick={()=>confirm(proposalByTask[task.id])}>确认分派</button>
                </div>}
              </div>}
            </article>):<div className="empty-state">当前没有待分派任务。可以创建新任务，或查看公司总览。</div>}
          </section>
          <section className="panel-card"><div className="panel-heading"><div><h2>已分派任务</h2><p>确认分派后，任务进入待执行，不会自动启动 Agent。</p></div></div>
            {tasks.filter(t=>t.owner_agent_id).map(t=><div className="assigned-row" key={t.id}><div className="grow"><strong>{t.title}</strong><small>{agentMap.get(t.owner_agent_id!)?.display_name||"Agent"} · {riskLabel[t.risk_level]||t.risk_level}</small><div className="requirement-chips">{(t.required_capabilities||[]).map(req=><span key={req.code}>{req.code} · ≥{req.min_proficiency}/5</span>)}</div></div><span className={`pill ${t.status}`}>{taskLabel[t.status]||t.status}</span></div>)}
          </section>
        </>}
        <footer className="footer-note">OrgOS · 调度决策可解释、人工确认、服务端复核 · 当前不启动 Agent 执行</footer>
      </div>
    </WorkbenchShell>;
}
