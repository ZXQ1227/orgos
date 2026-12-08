"use client";

import { apiFetch } from "../../lib/api";
import { WorkbenchShell } from "../../components/workbench-shell";
import { CandidateEvaluationPanel } from "../../components/candidate-evaluation-panel";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

type Org = { id: string; name: string };
type Evidence = { id: string; source_type: string; source_id: string; source_hash: string };
type Experience = {
  id: string; source_run_id: string; source_agent_id: string; experience_type: string;
  title: string; summary: string; confidence: number; status: string; version: number;
  content_hash: string; created_at: string; evidence: Evidence[];
};
type Candidate = {
  id: string; experience_id: string; assessment_id: string; source_agent_id: string;
  status: string; candidate_policy_version: string; current_revision: number;
  created_at: string; updated_at: string;
  revision: { id: string; revision: number; proposal_json: { display_name: string; purpose: string };
    content_hash: string; created_at: string };
};
type CandidatePage = { items: Candidate[]; total: number; limit: number; offset: number; has_more: boolean };
type Assessment = { id: string; score: number; integrity_status: string; assessed_at: string; dimension_scores_json: Record<string, number>; signals_json: Record<string, unknown> };

async function api<T>(path: string): Promise<T> {
  const response = await apiFetch(`/api/orgos/api/v1${path}`, { cache: "no-store" });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body.detail || `请求失败 (${response.status})`);
  return body as T;
}

async function mutate<T>(path: string, method: "POST", payload?: unknown): Promise<T> {
  const response = await apiFetch(`/api/orgos/api/v1${path}`, {
    method,
    headers: { "Content-Type": "application/json" },
    body: payload === undefined ? undefined : JSON.stringify(payload),
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body.detail || `请求失败 (${response.status})`);
  return body as T;
}

const experienceStatus: Record<string, string> = {
  pending_review: "待审核", accepted: "已接受", rejected: "已拒绝", archived: "已归档",
};
const candidateStatus: Record<string, string> = {
  draft: "草稿", in_review: "待评审", approved_for_evaluation: "已批准评估",
  rejected: "已拒绝", superseded: "已被新版本替代", withdrawn: "已撤回",
};
const typeLabel: Record<string, string> = {
  execution_pattern: "执行模式", tool_usage_pattern: "工具使用模式",
  failure_pattern: "失败模式", decision_pattern: "决策模式",
};

export default function CapabilityEvolutionPage() {
  const [organizations, setOrganizations] = useState<Org[]>([]);
  const [orgId, setOrgId] = useState("");
  const [experiences, setExperiences] = useState<Experience[]>([]);
  const [candidates, setCandidates] = useState<Candidate[]>([]);
  const [candidateTotal, setCandidateTotal] = useState(0);
  const [tab, setTab] = useState<"experiences" | "candidates">("experiences");
  const [experienceStatusFilter, setExperienceStatusFilter] = useState("all");
  const [candidateStatusFilter, setCandidateStatusFilter] = useState("all");
  const [selectedExperience, setSelectedExperience] = useState<Experience | null>(null);
  const [selectedExperienceId, setSelectedExperienceId] = useState("");
  const [selectedCandidate, setSelectedCandidate] = useState<Candidate | null>(null);
  const [selectedAssessment, setSelectedAssessment] = useState<Assessment | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [refreshKey, setRefreshKey] = useState(0);
  const [decisionReason, setDecisionReason] = useState("");
  const [archiveReason, setArchiveReason] = useState("");
  const [mutationBusy, setMutationBusy] = useState(false);
  const loadSeqRef = useRef(0);

  useEffect(() => {
    let active = true;
    api<Org[]>("/organizations").then((items) => {
      if (!active) return;
      setOrganizations(items);
      const requested = new URLSearchParams(window.location.search).get("orgId");
      setOrgId(items.find((item) => item.id === requested)?.id || items[0]?.id || "");
    }).catch((cause) => {
      if (active) setError(cause instanceof Error ? cause.message : "组织加载失败");
    }).finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, []);

  const load = useCallback(async (organizationId: string) => {
    if (!organizationId) return;
    const seq = ++loadSeqRef.current;
    setLoading(true);
    setError("");
    setExperiences([]);
    setCandidates([]);
    setCandidateTotal(0);
    setSelectedExperience(null);
    setSelectedCandidate(null);
    setSelectedAssessment(null);
    try {
      const [experienceRows, candidatePage] = await Promise.all([
        api<Experience[]>(`/organizations/${organizationId}/experiences?limit=100`),
        api<CandidatePage>(`/organizations/${organizationId}/skill-candidates?limit=100&offset=0`),
      ]);
      if (seq !== loadSeqRef.current) return;
      setExperiences(experienceRows);
      setCandidates(candidatePage.items);
      setCandidateTotal(candidatePage.total);
    } catch (cause) {
      if (seq !== loadSeqRef.current) return;
      setError(cause instanceof Error ? cause.message : "能力进化数据加载失败");
      setExperiences([]);
      setCandidates([]);
      setCandidateTotal(0);
    } finally {
      if (seq === loadSeqRef.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (orgId) void load(orgId);
  }, [orgId, refreshKey, load]);

  useEffect(() => {
    if (!orgId) return;
    const requested = new URLSearchParams(window.location.search).get("experienceId") || "";
    setSelectedExperienceId(requested);
  }, [orgId]);

  useEffect(() => {
    if (!orgId || !selectedExperienceId) {
      setSelectedExperience(null);
      setSelectedAssessment(null);
      return;
    }
    let active = true;
    api<Experience>(`/organizations/${orgId}/experiences/${selectedExperienceId}`)
      .then(async (item) => {
        if (!active) return;
        setSelectedExperience(item);
        if (item.status === "accepted" || item.status === "archived") {
          const assessments = await api<Assessment[]>(
            `/organizations/${orgId}/experiences/${item.id}/assessments?limit=1`,
          );
          if (active) setSelectedAssessment(assessments[0] || null);
        }
      })
      .catch((cause) => { if (active) setError(cause instanceof Error ? cause.message : "经验详情读取失败"); });
    return () => { active = false; };
  }, [orgId, selectedExperienceId, refreshKey]);

  const decideExperience = async (decision: "accept" | "reject") => {
    if (!selectedExperience || mutationBusy) return;
    if (decision === "reject" && !decisionReason.trim()) {
      setError("拒绝经验前请填写原因。");
      return;
    }
    setMutationBusy(true);
    setError("");
    try {
      const updated = await mutate<Experience>(
        `/organizations/${orgId}/experiences/${selectedExperience.id}/decision`,
        "POST",
        { decision, reason: decisionReason.trim() || undefined, expected_version: selectedExperience.version },
      );
      setSelectedExperience(updated);
      setDecisionReason("");
      setRefreshKey((value) => value + 1);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "经验审核失败");
    } finally {
      setMutationBusy(false);
    }
  };

  const runAssessment = async () => {
    if (!selectedExperience || mutationBusy || selectedExperience.status !== "accepted") return;
    setMutationBusy(true);
    setError("");
    try {
      const result = await mutate<Assessment>(
        `/organizations/${orgId}/experiences/${selectedExperience.id}/assessments`,
        "POST",
      );
      setSelectedAssessment(result);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "质量评估失败");
    } finally {
      setMutationBusy(false);
    }
  };

  const archiveExperience = async () => {
    if (!selectedExperience || mutationBusy || !archiveReason.trim()) return;
    setMutationBusy(true);
    setError("");
    try {
      const updated = await mutate<Experience>(
        `/organizations/${orgId}/experiences/${selectedExperience.id}/archive`,
        "POST",
        { reason: archiveReason.trim(), expected_version: selectedExperience.version },
      );
      setSelectedExperience(updated);
      setArchiveReason("");
      setRefreshKey((value) => value + 1);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "归档经验失败");
    } finally {
      setMutationBusy(false);
    }
  };

  const currentOrg = organizations.find((item) => item.id === orgId);
  const visibleExperiences = useMemo(() => experiences.filter((item) =>
    experienceStatusFilter === "all" || item.status === experienceStatusFilter
  ), [experiences, experienceStatusFilter]);
  const visibleCandidates = useMemo(() => candidates.filter((item) =>
    candidateStatusFilter === "all" || item.status === candidateStatusFilter
  ), [candidates, candidateStatusFilter]);

  const experienceCounts = useMemo(() => ({
    total: experiences.length,
    pending: experiences.filter((item) => item.status === "pending_review").length,
    accepted: experiences.filter((item) => item.status === "accepted").length,
    rejected: experiences.filter((item) => item.status === "rejected").length,
  }), [experiences]);

  if (loading && !organizations.length) return <main className="loading">正在加载能力进化中心…</main>;
  if (!organizations.length) return <main className="onboarding"><h1>请先创建公司</h1><Link href="/">返回 OrgOS</Link></main>;

  return (
    <WorkbenchShell activePath="/capabilities" workspaceSwitcher={
      <label className="company-switcher">
        <span className="company-avatar">{currentOrg?.name.slice(0, 1) || "O"}</span>
        <span className="company-name">{currentOrg?.name || "选择组织"}</span>
        <select aria-label="切换组织" value={orgId} onChange={(event) => {
          setOrgId(event.target.value);
          window.history.replaceState(null, "", "/capabilities");
        }}>
          {organizations.map((org) => <option key={org.id} value={org.id}>{org.name}</option>)}
        </select>
      </label>
    }>
      <main className="capability-page">
        <header className="hero">
          <div>
            <div className="eyebrow">ORGOS / CAPABILITY EVOLUTION</div>
            <h1>能力进化中心</h1>
            <p>把真实执行沉淀为可验证的经验，再经过治理形成可复用技能。</p>
          </div>
          <button onClick={() => setRefreshKey((value) => value + 1)}>刷新数据</button>
        </header>

        <section className="metrics">
          <article><span>可见经验</span><strong>{experienceCounts.total}</strong><small>最近 100 条范围内</small></article>
          <article><span>待审核经验</span><strong>{experienceCounts.pending}</strong><small>需要 owner 审核</small></article>
          <article><span>已接受经验</span><strong>{experienceCounts.accepted}</strong><small>可进入质量评估</small></article>
          <article><span>Skill Candidates</span><strong>{candidateTotal}</strong><small>非可执行提案</small></article>
        </section>

        <section className="principle">
          <strong>治理边界</strong>
          <span>经验接受不等于技能发布，评估通过不等于审批通过，Candidate 不会授予 Tool 权限或改变 Agent 执行权限。</span>
        </section>

        {error && <div className="error">{error}</div>}
        <section className="workspace">
          <div className="tabs">
            <button className={tab === "experiences" ? "active" : ""} onClick={() => setTab("experiences")}>执行经验 <small>{experienceCounts.total}</small></button>
            <button className={tab === "candidates" ? "active" : ""} onClick={() => setTab("candidates")}>Skill Candidates <small>{candidateTotal}</small></button>
          </div>

          {tab === "experiences" ? (
            <>
              <div className="filters">
                <label>状态
                  <select value={experienceStatusFilter} onChange={(event) => setExperienceStatusFilter(event.target.value)}>
                    <option value="all">全部状态</option>
                    <option value="pending_review">待审核</option>
                    <option value="accepted">已接受</option>
                    <option value="rejected">已拒绝</option>
                    <option value="archived">已归档</option>
                  </select>
                </label>
                <span>只显示当前身份有权访问的经验，最多读取最近 100 条</span>
              </div>
              {loading ? <div className="empty">正在读取经验…</div> : visibleExperiences.length ? (
                <div className="record-list">
                  {visibleExperiences.map((item) => (
                    <button className="record" key={item.id} onClick={() => {
                      setSelectedExperienceId(item.id);
                      window.history.pushState(null, "", `/capabilities?orgId=${orgId}&experienceId=${item.id}`);
                    }}>
                      <div className="record-top"><span>{typeLabel[item.experience_type] || item.experience_type}</span><span className={`status ${item.status}`}>{experienceStatus[item.status] || item.status}</span></div>
                      <h3>{item.title}</h3>
                      <p>{item.summary}</p>
                      <div className="record-meta"><span>Agent {item.source_agent_id.slice(0, 8)}</span><span>v{item.version}</span><span>{item.evidence.length} 条证据引用</span><span>{new Date(item.created_at).toLocaleString()}</span></div>
                    </button>
                  ))}
                </div>
              ) : <div className="empty">当前筛选下没有可见经验。</div>}
            </>
          ) : (
            <>
              <div className="filters">
                <label>状态
                  <select value={candidateStatusFilter} onChange={(event) => setCandidateStatusFilter(event.target.value)}>
                    <option value="all">全部状态</option>
                    <option value="draft">草稿</option>
                    <option value="in_review">待评审</option>
                    <option value="approved_for_evaluation">已批准评估</option>
                    <option value="rejected">已拒绝</option>
                    <option value="superseded">已被替代</option>
                    <option value="withdrawn">已撤回</option>
                  </select>
                </label>
                <span>Candidate 是不可执行提案，不是已发布 Skill；当前展示最近 100 条</span>
              </div>
              {loading ? <div className="empty">正在读取候选技能…</div> : visibleCandidates.length ? (
                <div className="record-list">
                  {visibleCandidates.map((item) => (
                    <article className="record" key={item.id}>
                      <div className="record-top"><span>Candidate · r{item.current_revision}</span><span className={`status ${item.status}`}>{candidateStatus[item.status] || item.status}</span></div>
                      <h3>{item.revision.proposal_json.display_name}</h3>
                      <p>{item.revision.proposal_json.purpose}</p>
                      <div className="record-meta"><span>来源经验 {item.experience_id.slice(0, 8)}</span><span>策略 {item.candidate_policy_version}</span><span>Agent {item.source_agent_id.slice(0, 8)}</span></div>
                      <small className="hash">Revision hash · {item.revision.content_hash.slice(0, 16)}…</small>
                      <button className="source-link" onClick={() => { setSelectedExperienceId(item.experience_id); window.history.pushState(null, "", `/capabilities?orgId=${orgId}&experienceId=${item.experience_id}`); }}>查看来源经验 →</button>
                      <button className="source-link" onClick={() => setSelectedCandidate(item)}>评估与人工审查 →</button>
                    </article>
                  ))}
                </div>
              ) : <div className="empty">当前筛选下没有可见 Candidate。</div>}
            </>
          )}
        </section>

        {selectedCandidate && (
          <section className="detail">
            <div className="detail-head">
              <div>
                <div className="eyebrow">CANDIDATE EVALUATION / FINAL REVIEW</div>
                <h2>{selectedCandidate.revision.proposal_json.display_name}</h2>
              </div>
              <button onClick={() => setSelectedCandidate(null)}>关闭审查</button>
            </div>
            <p>{selectedCandidate.revision.proposal_json.purpose}</p>
            <CandidateEvaluationPanel
              key={`${orgId}:${selectedCandidate.id}`}
              organizationId={orgId}
              candidateId={selectedCandidate.id}
              revision={selectedCandidate.current_revision}
              candidateStatus={selectedCandidate.status}
            />
          </section>
        )}

        {selectedExperience && (
          <section className="detail">
            <div className="detail-head"><div><div className="eyebrow">EXPERIENCE DETAIL</div><h2>{selectedExperience.title}</h2></div><button onClick={() => { setSelectedExperienceId(""); setSelectedExperience(null); setSelectedAssessment(null); window.history.pushState(null, "", `/capabilities?orgId=${orgId}`); }}>关闭详情</button></div>
            <p>{selectedExperience.summary}</p>
            <div className="detail-grid">
              <span>状态：{experienceStatus[selectedExperience.status] || selectedExperience.status}</span>
              <span>版本：v{selectedExperience.version}</span>
              <span>置信度：{Math.round(selectedExperience.confidence * 100)}%</span>
              <span>证据引用：{selectedExperience.evidence.length}</span>
              <span>源 Run：{selectedExperience.source_run_id}</span>
              <span>内容哈希：{selectedExperience.content_hash.slice(0, 20)}…</span>
            </div>
            {selectedAssessment ? (
              <div className="assessment">
                <strong>质量评估：{selectedAssessment.score}/100</strong>
                <span>完整性：{selectedAssessment.integrity_status}</span>
                <span>评估时间：{new Date(selectedAssessment.assessed_at).toLocaleString()}</span>
                <div className="assessment-dimensions">
                  {Object.entries(selectedAssessment.dimension_scores_json || {}).map(([name, score]) => (
                    <span key={name}>{name}：{score}</span>
                  ))}
                </div>
              </div>
            ) : selectedExperience.status === "accepted" ? (
              <div className="action-panel">
                <p>该经验已接受，可以生成不可变的确定性质量评估快照。</p>
                <button disabled={mutationBusy} onClick={() => void runAssessment()}>{mutationBusy ? "处理中…" : "运行质量评估"}</button>
              </div>
            ) : null}
            {selectedExperience.status === "pending_review" && (
              <div className="action-panel">
                <label>审核意见（拒绝时必填）
                  <textarea value={decisionReason} maxLength={2000} onChange={(event) => setDecisionReason(event.target.value)} placeholder="记录接受或拒绝的依据，最多 2000 字" />
                </label>
                <div className="action-buttons">
                  <button disabled={mutationBusy} onClick={() => void decideExperience("accept")}>接受经验</button>
                  <button className="danger" disabled={mutationBusy || !decisionReason.trim()} onClick={() => void decideExperience("reject")}>拒绝经验</button>
                </div>
                <small>审核基于当前版本 v{selectedExperience.version}；若期间发生并发修改，服务端会拒绝过期操作。</small>
              </div>
            )}
            {selectedExperience.status === "accepted" && (
              <div className="action-panel archive-panel">
                <label>归档原因
                  <textarea value={archiveReason} maxLength={2000} onChange={(event) => setArchiveReason(event.target.value)} placeholder="说明为什么不再将该经验作为当前有效参考" />
                </label>
                <button className="danger" disabled={mutationBusy || !archiveReason.trim()} onClick={() => void archiveExperience()}>归档经验</button>
              </div>
            )}
            <h3>Evidence References</h3>
            {selectedExperience.evidence.map((item) => <div className="evidence" key={item.id}><span>{item.source_type}</span><code>{item.source_id}</code><code>{item.source_hash.slice(0, 20)}…</code></div>)}
          </section>
        )}
      </main>
      <style jsx>{`
        .capability-page{max-width:1180px;margin:0 auto;padding:30px 34px 56px;color:#25332a}
        .hero{display:flex;align-items:flex-end;justify-content:space-between;gap:20px;margin-bottom:22px}
        .eyebrow{font-size:10px;letter-spacing:.14em;color:#819086;font-weight:700}
        h1{font-size:28px;letter-spacing:-.04em;margin:8px 0}
        .hero p{margin:0;color:#7a877e;font-size:12px}
        button{border:1px solid #dfe7df;border-radius:8px;background:#fff;color:#405548;padding:9px 13px;font-size:12px;cursor:pointer}
        .metrics{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin-bottom:14px}
        .metrics article{background:#fff;border:1px solid #e8ede8;border-radius:12px;padding:15px;display:flex;flex-direction:column;gap:7px}
        .metrics span{font-size:11px;color:#7d8b81}.metrics strong{font-size:27px;letter-spacing:-.04em}.metrics small{font-size:10px;color:#9aa59d}
        .principle{display:flex;gap:12px;padding:12px 14px;background:#f4f7f4;border-radius:9px;color:#66756a;font-size:11px;margin-bottom:18px}
        .principle strong{color:#3d5d45;white-space:nowrap}
        .workspace,.detail{background:#fff;border:1px solid #e8ede8;border-radius:14px;padding:18px;margin-top:16px}
        .tabs{display:flex;gap:8px;border-bottom:1px solid #edf0ed;margin:-2px 0 15px}
        .tabs button{border:0;border-radius:0;background:transparent;color:#7b887e;padding:10px 12px;border-bottom:2px solid transparent}
        .tabs button.active{color:#315a3d;border-bottom-color:#6e9a78;font-weight:650}
        .tabs small{margin-left:5px;color:#9aa59d}
        .filters{display:flex;align-items:center;justify-content:space-between;gap:12px;margin:12px 0 14px;color:#8b978e;font-size:10px}
        .filters label{display:flex;align-items:center;gap:8px;color:#66756a}
        .filters select{border:1px solid #e2e9e2;border-radius:7px;padding:7px 9px;background:#fff;color:#435348;font-size:11px}
        .record-list{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
        .record{display:block;width:100%;text-align:left;text-decoration:none;color:inherit;border:1px solid #edf0ed;border-radius:10px;padding:14px;min-width:0;background:#fff}
        .record-top{display:flex;align-items:center;justify-content:space-between;gap:8px;font-size:10px;color:#8c998f}
        .record h3{font-size:14px;margin:10px 0 6px;color:#33463a}
        .record p{font-size:11px;color:#78857b;line-height:1.6;margin:0 0 12px}
        .record-meta{display:flex;gap:10px;flex-wrap:wrap;font-size:9px;color:#99a49b}
        .status{border-radius:5px;padding:4px 6px;background:#f2f4f2;color:#758078}
        .status.pending_review,.status.in_review{background:#fff7e9;color:#9c6a27}
        .status.accepted,.status.approved_for_evaluation{background:#eff7f0;color:#477151}
        .status.rejected{background:#fff1ef;color:#b34f43}
        .hash{display:block;margin-top:9px;color:#9aa59d;font-size:9px}
        .source-link{display:inline-block;margin-top:10px;font-size:10px;color:#426b4c;text-decoration:none;border:0;background:transparent;padding:0}
        .empty{padding:42px 10px;text-align:center;color:#8b978e;font-size:12px}
        .error{background:#fff4f1;color:#a34c3f;padding:10px 12px;border-radius:8px;font-size:11px;margin:12px 0}
        .detail-head{display:flex;align-items:center;justify-content:space-between;gap:12px}
        .detail-head h2{font-size:18px;margin:7px 0}
        .detail-head button{font-size:11px;color:#426b4c;text-decoration:none;border:0;background:transparent;padding:4px}
        .detail>p{font-size:12px;color:#758279;line-height:1.7}
        .detail-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:9px;margin:14px 0;color:#758279;font-size:10px}
        .assessment{padding:10px;background:#f2f7f2;border-radius:8px;font-size:11px;color:#426b4c;margin:12px 0}
        .detail h3{font-size:12px;margin:16px 0 8px}
        .evidence{display:grid;grid-template-columns:110px minmax(0,1fr) minmax(0,1fr);gap:10px;padding:8px 0;border-top:1px solid #edf0ed;font-size:9px;color:#7b887e}
        .evidence code{overflow-wrap:anywhere}
        @media(max-width:760px){.capability-page{padding:20px 14px 40px}.hero{align-items:flex-start}.metrics{grid-template-columns:repeat(2,minmax(0,1fr))}.record-list{grid-template-columns:1fr}.filters{align-items:flex-start;flex-direction:column}.detail-grid{grid-template-columns:repeat(2,minmax(0,1fr))}.evidence{grid-template-columns:1fr}}
      `}</style>
    </WorkbenchShell>
  );
}
