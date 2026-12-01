"use client";

import { apiFetch } from "../../lib/api";

import { useCallback, useEffect, useMemo, useState } from "react";

type Org = { id: string; name: string };
type Agent = { id: string; display_name: string; status: string };
type Run = { id: string; task_id: string; agent_id: string; status: string; risk_level: string };
type Tool = {
  code: string; name: string; description: string; version: string; risk_level: string;
  requires_approval: boolean; execution_mode: string; side_effect_mode: string; input_schema: Record<string, unknown>; enabled: boolean;
};
type Grant = { id: string; tool_code: string; enabled: boolean; reason: string };
type Call = {
  id: string; tool_code: string; status: string; risk_level: string; requires_approval: boolean;
  input_json: Record<string, unknown>; result_json?: Record<string, unknown> | null;
  error_message?: string | null; approval_reason?: string | null; created_at: string;
};
type RecoveryEvent = {
  id: string; event_type: string; actor_id: string; payload: Record<string, unknown>;
  event_hash: string; previous_event_hash?: string | null; occurred_at: string;
};
type RecoveryCase = {
  id: string; tool_call_id: string; status: string; episode: number; opened_reason: string; version: number;
  resolved_outcome?: string | null; resolution_action?: string | null;
  chain_valid: boolean; events: RecoveryEvent[];
};
const statusLabel: Record<string,string> = {
  awaiting_approval:"待审批", queued:"排队中", running:"执行中", completed:"已完成",
  failed:"失败", unknown_outcome:"结果待核实", rejected:"已拒绝", cancelled:"已取消",
};
async function api<T>(path:string, init?:RequestInit):Promise<T> {
  const res=await apiFetch(`/api/orgos/api/v1${path}`,{
    ...init,headers:{"Content-Type":"application/json",...(init?.headers||{})},cache:"no-store",
  });
  const body=await res.json().catch(()=>({}));
  if(!res.ok)throw new Error(body.detail||`请求失败 (${res.status})`);
  return body as T;
}

export default function ToolConsole() {
  const [orgs,setOrgs]=useState<Org[]>([]);
  const [orgId,setOrgId]=useState("");
  const [agents,setAgents]=useState<Agent[]>([]);
  const [runs,setRuns]=useState<Run[]>([]);
  const [tools,setTools]=useState<Tool[]>([]);
  const [grants,setGrants]=useState<Grant[]>([]);
  const [calls,setCalls]=useState<Call[]>([]);
  const [agentId,setAgentId]=useState("");
  const [runId,setRunId]=useState("");
  const [loading,setLoading]=useState(true);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  const [notice,setNotice]=useState("");
  const [approvalToken,setApprovalToken]=useState("");
  useEffect(()=>{
    const syncToken=()=>setApprovalToken(window.sessionStorage.getItem("orgos_access_token")||"");
    syncToken();
    window.addEventListener("orgos-auth-token-change",syncToken);
    return ()=>window.removeEventListener("orgos-auth-token-change",syncToken);
  },[]);
  const [recoveryCases,setRecoveryCases]=useState<RecoveryCase[]>([]);
  const [selectedRecoveryId,setSelectedRecoveryId]=useState("");
  const [evidenceSource,setEvidenceSource]=useState("");
  const [evidenceSummary,setEvidenceSummary]=useState("");
  const [evidenceReference,setEvidenceReference]=useState("");
  const [evidenceDetails,setEvidenceDetails]=useState("{}");

  const refresh=useCallback(async(id:string)=>{
    if(!id)return;
    const [a,r,t]=await Promise.all([
      api<Agent[]>(`/organizations/${id}/agents`),
      api<Run[]>(`/organizations/${id}/execution-runs?limit=200`),
      api<Tool[]>(`/organizations/${id}/tool-registry`),
    ]);
    setAgents(a);setRuns(r);setTools(t);
    if(!agentId&&a[0])setAgentId(a[0].id);
    if(!runId&&r.find(x=>x.status==="running"))setRunId(r.find(x=>x.status==="running")!.id);
  },[agentId,runId]);

  useEffect(()=>{
    let live=true;
    api<Org[]>("/organizations").then(rows=>{
      if(!live)return;setOrgs(rows);setOrgId(rows[0]?.id||"");
    }).catch(e=>{if(live)setError(e.message)}).finally(()=>{if(live)setLoading(false)});
    return()=>{live=false};
  },[]);
  useEffect(()=>{
    if(!orgId)return;
    let live=true;
    const load=()=>refresh(orgId).catch(e=>{if(live)setError(e.message)});
    void load();const timer=window.setInterval(load,10000);
    return()=>{live=false;window.clearInterval(timer)};
  },[orgId,refresh]);
  useEffect(()=>{
    if(!orgId||!agentId){setGrants([]);return}
    let live=true;
    api<Grant[]>(`/organizations/${orgId}/agents/${agentId}/tool-grants`)
      .then(x=>{if(live)setGrants(x)}).catch(e=>{if(live)setError(e.message)});
    return()=>{live=false};
  },[orgId,agentId]);
  useEffect(()=>{
    if(!orgId||!runId){setCalls([]);return}
    let live=true;
    const load=()=>api<Call[]>(`/organizations/${orgId}/execution-runs/${runId}/tool-calls`)
      .then(x=>{if(live)setCalls(x)}).catch(e=>{if(live)setError(e.message)});
    void load();const timer=window.setInterval(load,3000);
    return()=>{live=false;window.clearInterval(timer)};
  },[orgId,runId]);

  useEffect(()=>{
    if(!orgId||!approvalToken){setRecoveryCases([]);setSelectedRecoveryId("");return}
    let live=true;
    const load=()=>api<RecoveryCase[]>(`/organizations/${orgId}/tool-recovery/cases?status=open`,{
      headers:{"Authorization":"Bearer " + approvalToken},
    }).then(rows=>{if(live){setRecoveryCases(rows);if(!selectedRecoveryId&&rows[0])setSelectedRecoveryId(rows[0].id)}})
      .catch(e=>{if(live)setError(e.message)});
    void load();const timer=window.setInterval(load,10000);
    return()=>{live=false;window.clearInterval(timer)};
  },[orgId,approvalToken,selectedRecoveryId]);

  const grantMap=useMemo(()=>new Map(grants.map(g=>[g.tool_code,g])),[grants]);
  async function act(fn:()=>Promise<void>,message:string){
    setBusy(true);setError("");setNotice("");
    try{await fn();setNotice(message);await refresh(orgId);
      if(agentId){const next=await api<Grant[]>(`/organizations/${orgId}/agents/${agentId}/tool-grants`);setGrants(next)}
    }catch(e){setError(e instanceof Error?e.message:"操作失败")}
    finally{setBusy(false)}
  }
  async function toggleTool(tool:Tool){
    const reason=window.prompt(tool.enabled?"填写停用原因":"填写启用原因","人工审核后调整工具注册状态");
    if(!reason||reason.trim().length<3)return;
    await act(async()=>{await api(`/organizations/${orgId}/tool-registry/${tool.code}/enabled`,{
      method:"PUT",body:JSON.stringify({enabled:!tool.enabled,reason}),
      headers:{"Authorization":"Bearer " + approvalToken},
    })},tool.enabled?"工具已停用":"工具已启用");
  }
  async function toggleGrant(tool:Tool){
    const current=grantMap.get(tool.code);
    const enabled=!(current?.enabled||false);
    const reason=window.prompt(enabled?"填写授权原因":"填写撤销授权原因","仅授权当前 Agent 完成本项目所需能力");
    if(!reason||reason.trim().length<3)return;
    await act(async()=>{await api(`/organizations/${orgId}/agents/${agentId}/tool-grants`,{
      method:"POST",body:JSON.stringify({tool_code:tool.code,enabled,reason}),
      headers:{"Authorization":"Bearer " + approvalToken},
    })},enabled?"Agent 工具授权已更新":"Agent 工具授权已撤销");
  }
  async function createCall(tool:Tool){
    if(!runId){setError("请先选择一个正在执行的 Run");return}
    const example=tool.code==="calculator"?{expression:"(125 + 75) * 1.08"}:{code:"print('Hello from OrgOS sandbox')"};
    const raw=window.prompt(`输入 ${tool.name} 的 JSON 参数`,JSON.stringify(example,null,2));
    if(!raw)return;
    let input:Record<string,unknown>;
    try{input=JSON.parse(raw)}catch{setError("输入不是有效 JSON");return}
    await act(async()=>{await api(`/organizations/${orgId}/execution-runs/${runId}/tool-calls`,{
      method:"POST",body:JSON.stringify({
        tool_code:tool.code,input,idempotency_key:crypto.randomUUID(),
      }),
      headers:{"Authorization":"Bearer " + approvalToken},
    })},"工具调用已提交");
  }
  async function decide(call:Call,approved:boolean){
    const reason=window.prompt(approved?"填写批准原因":"填写拒绝原因","已检查工具参数与执行范围");
    if(!reason||reason.trim().length<3)return;
    await act(async()=>{await api(`/organizations/${orgId}/tool-calls/${call.id}/approval`,{
      method:"POST",body:JSON.stringify({approved,reason}),
      headers:{"Authorization":"Bearer " + approvalToken},
    })},approved?"工具调用已批准":"工具调用已拒绝");
  }

  async function addRecoveryEvidence(){
    const selected=recoveryCases.find(item=>item.id===selectedRecoveryId);
    if(!selected)return;
    let details:Record<string,unknown>;
    try{details=JSON.parse(evidenceDetails)}catch{setError("证据详情必须是有效 JSON");return}
    await act(async()=>{
      await api(`/organizations/${orgId}/tool-recovery/cases/${selected.id}/evidence`,{
        method:"POST",
        headers:{"Authorization":"Bearer " + approvalToken},
        body:JSON.stringify({
          evidence_type:"downstream_lookup",source:evidenceSource,
          reference:evidenceReference||null,summary:evidenceSummary,details,
        }),
      });
      const rows=await api<RecoveryCase[]>(`/organizations/${orgId}/tool-recovery/cases?status=open`,{
        headers:{"Authorization":"Bearer " + approvalToken},
      });
      setRecoveryCases(rows);
    },"外部证据已追加");
  }

  async function decideRecovery(outcome:"confirmed_succeeded"|"confirmed_not_executed"|"inconclusive"){
    const selected=recoveryCases.find(item=>item.id===selectedRecoveryId);
    if(!selected)return;
    const reason=window.prompt("填写核实依据与决策理由");
    if(!reason||reason.trim().length<3)return;
    let verifiedResult:Record<string,unknown>|undefined;
    if(outcome==="confirmed_succeeded"){
      const raw=window.prompt("粘贴从下游系统核实的结果 JSON");
      if(!raw)return;
      try{verifiedResult=JSON.parse(raw)}catch{setError("核实结果必须是有效 JSON");return}
    }
    await act(async()=>{
      await api(`/organizations/${orgId}/tool-recovery/cases/${selected.id}/resolve`,{
        method:"POST",
        headers:{"Authorization":"Bearer " + approvalToken},
        body:JSON.stringify({
          expected_version:selected.version,outcome,reason,verified_result:verifiedResult||null,
        }),
      });
      const rows=await api<RecoveryCase[]>(`/organizations/${orgId}/tool-recovery/cases?status=open`,{
        headers:{"Authorization":"Bearer " + approvalToken},
      });
      setRecoveryCases(rows);
      if(!rows.some(item=>item.id===selectedRecoveryId))setSelectedRecoveryId(rows[0]?.id||"");
    },outcome==="inconclusive"?"已记录暂缓决定":"恢复决策已提交");
  }

  if(loading)return <main className="loading">正在加载工具控制台…</main>;
  if(!orgs.length)return <main className="onboarding"><h1>请先创建公司</h1><a href="/">返回 OrgOS</a></main>;
  const selectedRun=runs.find(r=>r.id===runId);
  return <main className="shell">
    <aside className="sidebar">
      <div className="brand"><span className="brand-mark">O</span><span>OrgOS</span><span className="brand-tag">TOOLS</span></div>
      <div className="company-switcher"><span className="company-avatar">{orgs.find(o=>o.id===orgId)?.name.slice(0,1)}</span><span className="company-name">{orgs.find(o=>o.id===orgId)?.name}</span><select aria-label="切换公司" value={orgId} onChange={e=>{setOrgId(e.target.value);setAgentId("");setRunId("")}}>{orgs.map(o=><option key={o.id} value={o.id}>{o.name}</option>)}</select></div>
      <div className="nav-label">RUNTIME CONTROL</div>
      <nav><a className="nav-item" href="/execution"><span>▶</span>执行控制台</a><a className="nav-item active" href="/tools"><span>⌘</span>工具与沙箱</a><a className="nav-item" href="/dispatch"><span>☷</span>调度工作台</a></nav>
      <div className="sidebar-bottom"><span className="status-dot"/>Tool Runtime<small>Phase 2.4</small></div>
    </aside>
    <section className="main-panel">
      <header className="topbar"><div><span className="breadcrumb">ORGOS / RUNTIME /</span>工具与沙箱</div><div className="topbar-right"><a className="text-button" href="/">← 公司工作台</a><a className="text-button" href="/execution">执行控制台</a></div></header>
      <div className="content">
        {error&&<div className="alert error">{error}<button onClick={()=>setError("")}>×</button></div>}
        {notice&&<div className="alert success">{notice}<button onClick={()=>setNotice("")}>×</button></div>}
        <div className="section-title"><div><div className="eyebrow">AGENT TOOL RUNTIME</div><h1>工具与沙箱</h1><p>工具先注册、再授权、按风险审批，最后由独立 Worker 执行并记录结果。</p></div></div>
        <div className="panel" style={{marginBottom:16}}>
          <label htmlFor="approval-token">API / 审批身份令牌</label>
          <input id="approval-token" type="password" autoComplete="off" value={approvalToken}
            onChange={event=>{const value=event.target.value;setApprovalToken(value);if(value.trim())window.sessionStorage.setItem("orgos_access_token",value.trim());else window.sessionStorage.removeItem("orgos_access_token");window.dispatchEvent(new Event("orgos-auth-token-change"))}}
            placeholder="粘贴由身份服务签发的短时 Bearer Token" />
          <small>令牌仅保存在当前浏览器标签页会话中。按操作需要 tool.invoke、tool.grant、tool.registry.manage、tool.approve 或 tool.recovery.manage；高风险审批还需要 tool.approve.high，并限定组织与 Agent 范围。</small>
        </div>
        <div className="runtime-banner danger"><strong>安全边界提醒</strong><span>审批、Agent 工具授权和注册表写操作已要求短时签名身份令牌及组织/Agent 权限范围；其他 OrgOS API 尚未统一认证与租户隔离，仍只应在本地可信环境运行。Python 沙箱默认关闭，容器隔离不等于能抵御恶意代码的强安全边界。</span></div>
        <section className="panel-card">
          <div className="panel-heading"><div><h2>Agent 工具授权</h2><p>授权是组织级显式 Grant，不因 Agent 角色变化自动继承</p></div></div>
          <div className="tool-selectors">
            <label>选择 Agent<select value={agentId} onChange={e=>setAgentId(e.target.value)}>{agents.map(a=><option key={a.id} value={a.id}>{a.display_name} · {a.status}</option>)}</select></label>
            <label>关联执行 Run<select value={runId} onChange={e=>setRunId(e.target.value)}><option value="">选择 Run</option>{runs.map(r=><option key={r.id} value={r.id}>{r.id.slice(0,8)} · {statusLabel[r.status]||r.status}</option>)}</select></label>
          </div>
          <div className="runtime-note">手动调试调用要求所选 Run 处于 running 状态。模型自动函数调用循环尚未接入，当前页面用于注册、授权、验证和治理工具接口。</div>
        </section>
        <section className="panel-card">
          <div className="panel-heading"><div><h2>工具注册表</h2><p>{tools.length} 个工具定义 · 工具启用与 Agent 授权是两道独立开关</p></div></div>
          <div className="tool-grid">{tools.map(tool=>{
            const grant=grantMap.get(tool.code);
            return <article className="tool-card" key={tool.code}>
              <div className="tool-card-top"><div><strong>{tool.name}</strong><small>{tool.code} · v{tool.version}</small></div><span className={`pill ${tool.enabled?"completed":"neutral"}`}>{tool.enabled?"已启用":"已停用"}</span></div>
              <p>{tool.description}</p>
              <div className="tool-tags"><span>{tool.risk_level} risk</span><span>{tool.requires_approval?"需人工审批":"免审批"}</span><span>{tool.execution_mode}</span></div>
              <pre>{JSON.stringify(tool.input_schema,null,2)}</pre>
              <div className="tool-card-actions">
                <button disabled={busy} onClick={()=>toggleTool(tool)}>{tool.enabled?"停用工具":"启用工具"}</button>
                <button disabled={busy||!tool.enabled||!agentId} onClick={()=>toggleGrant(tool)}>{grant?.enabled?"撤销 Agent 授权":"授权给当前 Agent"}</button>
                <button className="primary-button compact" disabled={busy||!tool.enabled||!grant?.enabled||selectedRun?.status!=="running"} onClick={()=>createCall(tool)}>调试调用</button>
              </div>
            </article>
          })}</div>
        </section>
        <section className="panel-card">
          <div className="panel-heading"><div><h2>Unknown Outcome 恢复中心</h2><p>{recoveryCases.length} 个待核实案例 · 先收集下游证据，再做恢复决策</p></div></div>
          {!approvalToken?<div className="empty-state">输入含 tool.recovery.manage 权限的身份令牌以查看恢复案例。</div>:
          recoveryCases.length===0?<div className="empty-state">当前没有待核实案例。</div>:<div className="recovery-layout">
            <div className="recovery-case-list">{recoveryCases.map(item=><button key={item.id}
              className={selectedRecoveryId===item.id?"recovery-case selected":"recovery-case"}
              onClick={()=>setSelectedRecoveryId(item.id)}>
              <strong>{item.opened_reason}</strong><small>{item.tool_call_id.slice(0,8)} · Episode {item.episode} · v{item.version}</small>
            </button>)}</div>
            {(()=>{const selected=recoveryCases.find(item=>item.id===selectedRecoveryId);if(!selected)return null;return <div className="recovery-detail">
              <div className="tool-card-top"><strong>核实案例 {selected.id.slice(0,8)} · Episode {selected.episode}</strong><span className={selected.chain_valid?"pill completed":"pill failed"}>{selected.chain_valid?"审计链有效":"审计链异常"}</span></div>
              <p>Tool Call：{selected.tool_call_id}</p>
              <p>事件记录：{selected.events.length} 条</p>
              <div className="recovery-events">{selected.events.map(event=><div key={event.id} className="recovery-event">
                <strong>{event.event_type}</strong><small>{event.actor_id} · {new Date(event.occurred_at).toLocaleString()}</small>
                <code>{event.event_hash}</code>
                {typeof event.payload.summary==="string"&&<p>{event.payload.summary}</p>}
                {typeof event.payload.reason==="string"&&<p>{event.payload.reason}</p>}
                <pre>{JSON.stringify(event.payload,null,2)}</pre>
              </div>)}</div>
              <div className="recovery-evidence-form">
                <h3>追加调查记录</h3>
                <p>此表单记录人工核验信息，不会自动成为可信回执。用于恢复决策的外部证据必须由已配置的下游适配器提交组织级签名；未签名记录仅供参考。</p>
                <input value={evidenceSource} onChange={e=>setEvidenceSource(e.target.value)} placeholder="证据来源，例如 billing-api"/>
                <input value={evidenceReference} onChange={e=>setEvidenceReference(e.target.value)} placeholder="外部请求 ID / 交易流水号（可选）"/>
                <textarea value={evidenceSummary} onChange={e=>setEvidenceSummary(e.target.value)} placeholder="描述你在下游系统看到的事实"/>
                <textarea value={evidenceDetails} onChange={e=>setEvidenceDetails(e.target.value)} rows={3} />
                <button disabled={busy||!evidenceSource.trim()||evidenceSummary.trim().length<3} onClick={addRecoveryEvidence}>追加证据</button>
              </div>
              <div className="recovery-decisions">
                <h3>核实结果与恢复决策</h3>
                <p>确认成功需要提供符合原工具输出契约、且与签名回执绑定的结果 JSON。确认未执行也必须有当前 Episode 的可信回执，系统会保留原 ToolCall 与 Idempotency Key，并清除旧审批；结果仍不明确则保持案例打开。</p>
                <button className="primary-button compact" disabled={busy} onClick={()=>decideRecovery("confirmed_succeeded")}>确认已成功</button>
                <button disabled={busy} onClick={()=>decideRecovery("confirmed_not_executed")}>确认未执行，重新排队</button>
                <button className="subtle-danger" disabled={busy} onClick={()=>decideRecovery("inconclusive")}>仍不确定，继续调查</button>
              </div>
            </div>})()}
          </div>}
        </section>
        <section className="panel-card">
          <div className="panel-heading"><div><h2>工具调用记录</h2><p>{selectedRun?selectedRun.id:"尚未选择执行 Run"} · 每次调用均保留输入摘要、结果摘要和审计状态</p></div></div>
          {!runId?<div className="empty-state">选择一个执行 Run 以查看工具调用。</div>:calls.length===0?<div className="empty-state">当前 Run 尚无工具调用。</div>:calls.map(call=><article className="tool-call-card" key={call.id}>
            <div className="tool-card-top"><div><strong>{call.tool_code}</strong><small>{call.id.slice(0,8)} · {new Date(call.created_at).toLocaleString()}</small></div><span className={`pill ${call.status}`}>{statusLabel[call.status]||call.status}</span></div>
            <pre>{JSON.stringify(call.input_json,null,2)}</pre>
            {call.result_json&&<pre>{JSON.stringify(call.result_json,null,2)}</pre>}
            {call.error_message&&<p className="tool-error">{call.error_message}</p>}
            {call.status==="awaiting_approval"&&<div className="tool-card-actions"><button className="primary-button compact" disabled={busy} onClick={()=>decide(call,true)}>批准调用</button><button className="subtle-danger" disabled={busy} onClick={()=>decide(call,false)}>拒绝调用</button></div>}
          </article>)}
        </section>
      </div>
    </section>
  </main>;
}
