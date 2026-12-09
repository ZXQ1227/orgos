"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { CandidateEvaluationPanel } from "../../components/candidate-evaluation-panel";
import { Icon } from "../../components/icon";
import { OrganizationSwitcher } from "../../components/organization-switcher";
import { Notices, PageHeader } from "../../components/page-parts";
import { SideDrawer } from "../../components/side-drawer";
import { StatusBadge } from "../../components/status-badge";
import { WorkbenchShell } from "../../components/workbench-shell";
import { apiJson, errorMessage, postJson } from "../../lib/api";
import { patchQuery, readQueryParam, useOrganizations } from "../../lib/use-organizations";

type Evidence = { id: string; source_type: string; source_id: string; source_hash: string };
type Experience = {
  id: string;
  source_run_id: string;
  source_agent_id: string;
  experience_type: string;
  title: string;
  summary: string;
  confidence: number;
  status: string;
  version: number;
  content_hash: string;
  created_at: string;
  evidence: Evidence[];
};
type Candidate = {
  id: string;
  experience_id: string;
  assessment_id: string;
  source_agent_id: string;
  status: string;
  candidate_policy_version: string;
  current_revision: number;
  created_at: string;
  updated_at: string;
  revision: {
    id: string;
    revision: number;
    proposal_json: { display_name: string; purpose: string };
    content_hash: string;
    created_at: string;
  };
};
type CandidatePage = { items: Candidate[]; total: number; limit: number; offset: number; has_more: boolean };
type Assessment = {
  id: string;
  score: number;
  integrity_status: string;
  assessed_at: string;
  dimension_scores_json: Record<string, number>;
  signals_json: Record<string, unknown>;
};

const experienceStatus: Record<string, string> = {
  pending_review: "待审核",
  accepted: "已接受",
  rejected: "已拒绝",
  archived: "已归档",
};
const candidateStatus: Record<string, string> = {
  draft: "草稿",
  in_review: "待评审",
  approved_for_evaluation: "已批准评估",
  rejected: "已拒绝",
  superseded: "已被新版本替代",
  withdrawn: "已撤回",
};
const typeLabel: Record<string, string> = {
  execution_pattern: "执行模式",
  tool_usage_pattern: "工具使用模式",
  failure_pattern: "失败模式",
  decision_pattern: "决策模式",
};

export default function CapabilityEvolutionPage() {
  const { organizations, orgId, setOrgId, loading: orgsLoading, error: orgsError } = useOrganizations();
  const loadSeqRef = useRef(0);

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
        apiJson<Experience[]>(`/organizations/${organizationId}/experiences?limit=100`),
        apiJson<CandidatePage>(`/organizations/${organizationId}/skill-candidates?limit=100&offset=0`),
      ]);
      if (seq !== loadSeqRef.current) return;
      setExperiences(experienceRows);
      setCandidates(candidatePage.items);
      setCandidateTotal(candidatePage.total);
    } catch (cause) {
      if (seq !== loadSeqRef.current) return;
      setError(errorMessage(cause, "能力进化数据加载失败"));
      setExperiences([]);
      setCandidates([]);
      setCandidateTotal(0);
    } finally {
      if (seq === loadSeqRef.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (orgId) void load(orgId);
    else setLoading(false);
  }, [orgId, refreshKey, load]);

  useEffect(() => {
    if (!orgId) return;
    setSelectedExperienceId(readQueryParam("experienceId"));
  }, [orgId]);

  useEffect(() => {
    if (!orgId || !selectedExperienceId) {
      setSelectedExperience(null);
      setSelectedAssessment(null);
      return;
    }
    let active = true;
    apiJson<Experience>(`/organizations/${orgId}/experiences/${selectedExperienceId}`)
      .then(async (item) => {
        if (!active) return;
        setSelectedExperience(item);
        if (item.status === "accepted" || item.status === "archived") {
          const assessments = await apiJson<Assessment[]>(`/organizations/${orgId}/experiences/${item.id}/assessments?limit=1`);
          if (active) setSelectedAssessment(assessments[0] || null);
        }
      })
      .catch((cause) => { if (active) setError(errorMessage(cause, "经验详情读取失败")); });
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
      const updated = await postJson<Experience>(`/organizations/${orgId}/experiences/${selectedExperience.id}/decision`, {
        decision,
        reason: decisionReason.trim() || undefined,
        expected_version: selectedExperience.version,
      });
      setSelectedExperience(updated);
      setDecisionReason("");
      setRefreshKey((value) => value + 1);
    } catch (cause) {
      setError(errorMessage(cause, "经验审核失败"));
    } finally {
      setMutationBusy(false);
    }
  };

  const runAssessment = async () => {
    if (!selectedExperience || mutationBusy || selectedExperience.status !== "accepted") return;
    setMutationBusy(true);
    setError("");
    try {
      const result = await postJson<Assessment>(`/organizations/${orgId}/experiences/${selectedExperience.id}/assessments`);
      setSelectedAssessment(result);
    } catch (cause) {
      setError(errorMessage(cause, "质量评估失败"));
    } finally {
      setMutationBusy(false);
    }
  };

  const archiveExperience = async () => {
    if (!selectedExperience || mutationBusy || !archiveReason.trim()) return;
    setMutationBusy(true);
    setError("");
    try {
      const updated = await postJson<Experience>(`/organizations/${orgId}/experiences/${selectedExperience.id}/archive`, {
        reason: archiveReason.trim(),
        expected_version: selectedExperience.version,
      });
      setSelectedExperience(updated);
      setArchiveReason("");
      setRefreshKey((value) => value + 1);
    } catch (cause) {
      setError(errorMessage(cause, "归档经验失败"));
    } finally {
      setMutationBusy(false);
    }
  };

  const visibleExperiences = useMemo(
    () => experiences.filter((item) => experienceStatusFilter === "all" || item.status === experienceStatusFilter),
    [experiences, experienceStatusFilter],
  );
  const visibleCandidates = useMemo(
    () => candidates.filter((item) => candidateStatusFilter === "all" || item.status === candidateStatusFilter),
    [candidates, candidateStatusFilter],
  );
  const experienceCounts = useMemo(() => ({
    total: experiences.length,
    pending: experiences.filter((item) => item.status === "pending_review").length,
    accepted: experiences.filter((item) => item.status === "accepted").length,
  }), [experiences]);

  if (orgsLoading) return <main className="loading">正在加载能力进化…</main>;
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
      activePath="/capabilities"
      workspaceSwitcher={<OrganizationSwitcher organizations={organizations} value={orgId} onChange={setOrgId} />}
      headerActions={
        <button type="button" className="icon-button" title="刷新数据" aria-label="刷新数据" onClick={() => setRefreshKey((v) => v + 1)}>
          <Icon name="refresh" size={15} />
        </button>
      }
    >
      <main className="content">
        <PageHeader
          eyebrow="ORGOS / CAPABILITY EVOLUTION"
          title="能力进化"
          detail="把真实执行沉淀为可验证的经验，再经过评估与人工审查形成候选技能提案。"
          actions={
            <button type="button" className="secondary-button" onClick={() => setRefreshKey((value) => value + 1)}>
              刷新数据
            </button>
          }
        />

        <section className="metric-grid">
          <article className="metric-card"><span>可见经验</span><strong>{experienceCounts.total}</strong><small>最近 100 条范围内</small></article>
          <article className="metric-card"><span>待审核经验</span><strong>{experienceCounts.pending}</strong><small>需要 owner 审核</small></article>
          <article className="metric-card"><span>已接受经验</span><strong>{experienceCounts.accepted}</strong><small>可进入质量评估</small></article>
          <article className="metric-card"><span>Skill Candidates</span><strong>{candidateTotal}</strong><small>非可执行提案</small></article>
        </section>

        <section className="governance-principle">
          <strong>治理边界</strong>
          <span>经验接受不等于技能发布，评估通过不等于审批通过，Candidate 不会授予 Tool 权限或改变 Agent 执行权限。</span>
        </section>

        <Notices error={error || orgsError} onClearError={() => setError("")} />

        <section className="panel-card">
          <div className="cap-tabs">
            <button type="button" className={tab === "experiences" ? "active" : ""} onClick={() => setTab("experiences")}>
              执行经验 <small>{experienceCounts.total}</small>
            </button>
            <button type="button" className={tab === "candidates" ? "active" : ""} onClick={() => setTab("candidates")}>
              Skill Candidates <small>{candidateTotal}</small>
            </button>
          </div>

          {tab === "experiences" ? (
            <>
              <div className="cap-filters">
                <label>
                  状态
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
              {loading ? (
                <div className="empty-state">正在读取经验…</div>
              ) : visibleExperiences.length ? (
                <div className="record-list">
                  {visibleExperiences.map((item) => (
                    <button
                      type="button"
                      className="record"
                      key={item.id}
                      onClick={() => {
                        setSelectedCandidate(null);
                        setSelectedExperienceId(item.id);
                        patchQuery({ orgId, experienceId: item.id });
                      }}
                    >
                      <div className="record-top">
                        <span>{typeLabel[item.experience_type] || item.experience_type}</span>
                        <StatusBadge status={item.status} label={experienceStatus[item.status] || item.status} />
                      </div>
                      <h3>{item.title}</h3>
                      <p>{item.summary}</p>
                      <div className="record-meta">
                        <span>Agent {item.source_agent_id.slice(0, 8)}</span>
                        <span>v{item.version}</span>
                        <span>{item.evidence.length} 条证据引用</span>
                        <span>{new Date(item.created_at).toLocaleString()}</span>
                      </div>
                    </button>
                  ))}
                </div>
              ) : (
                <div className="empty-state">当前筛选下没有可见经验。</div>
              )}
            </>
          ) : (
            <>
              <div className="cap-filters">
                <label>
                  状态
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
              {loading ? (
                <div className="empty-state">正在读取候选技能…</div>
              ) : visibleCandidates.length ? (
                <div className="record-list">
                  {visibleCandidates.map((item) => (
                    <article className="record" key={item.id}>
                      <div className="record-top">
                        <span>Candidate · r{item.current_revision}</span>
                        <StatusBadge status={item.status} label={candidateStatus[item.status] || item.status} />
                      </div>
                      <h3>{item.revision.proposal_json.display_name}</h3>
                      <p>{item.revision.proposal_json.purpose}</p>
                      <div className="record-meta">
                        <span>来源经验 {item.experience_id.slice(0, 8)}</span>
                        <span>策略 {item.candidate_policy_version}</span>
                        <span>Agent {item.source_agent_id.slice(0, 8)}</span>
                      </div>
                      <small className="hash">Revision hash · {item.revision.content_hash.slice(0, 16)}…</small>
                      <div className="record-actions">
                        <button
                          type="button"
                          className="text-button"
                          onClick={() => {
                            setSelectedCandidate(null);
                            setSelectedExperienceId(item.experience_id);
                            patchQuery({ orgId, experienceId: item.experience_id });
                          }}
                        >
                          查看来源经验 →
                        </button>
                        <button
                          type="button"
                          className="text-button"
                          onClick={() => {
                            setSelectedExperienceId("");
                            setSelectedExperience(null);
                            patchQuery({ experienceId: null });
                            setSelectedCandidate(item);
                          }}
                        >
                          评估与人工审查 →
                        </button>
                      </div>
                    </article>
                  ))}
                </div>
              ) : (
                <div className="empty-state">当前筛选下没有可见 Candidate。</div>
              )}
            </>
          )}
        </section>

      </main>

      <SideDrawer
        open={Boolean(selectedCandidate)}
        onClose={() => setSelectedCandidate(null)}
        size="lg"
        eyebrow="CANDIDATE EVALUATION / FINAL REVIEW"
        title={selectedCandidate?.revision.proposal_json.display_name || "候选技能审查"}
        subtitle={selectedCandidate?.revision.proposal_json.purpose}
        badge={
          selectedCandidate ? (
            <StatusBadge
              status={selectedCandidate.status}
              label={candidateStatus[selectedCandidate.status] || selectedCandidate.status}
            />
          ) : undefined
        }
      >
        {selectedCandidate && (
          <CandidateEvaluationPanel
            key={`${orgId}:${selectedCandidate.id}`}
            organizationId={orgId}
            candidateId={selectedCandidate.id}
            revision={selectedCandidate.current_revision}
            candidateStatus={selectedCandidate.status}
          />
        )}
      </SideDrawer>

      <SideDrawer
        open={Boolean(selectedExperience)}
        onClose={() => {
          setSelectedExperienceId("");
          setSelectedExperience(null);
          setSelectedAssessment(null);
          patchQuery({ experienceId: null });
        }}
        size="lg"
        eyebrow="EXPERIENCE DETAIL"
        title={selectedExperience?.title || "经验详情"}
        subtitle={selectedExperience?.summary}
        badge={
          selectedExperience ? (
            <StatusBadge
              status={selectedExperience.status}
              label={experienceStatus[selectedExperience.status] || selectedExperience.status}
            />
          ) : undefined
        }
        busy={mutationBusy}
      >
        {selectedExperience && (
          <>
            <Notices error={error} onClearError={() => setError("")} />
            <div className="detail-grid">
              <span>状态：{experienceStatus[selectedExperience.status] || selectedExperience.status}</span>
              <span>版本：v{selectedExperience.version}</span>
              <span>置信度：{Math.round(selectedExperience.confidence * 100)}%</span>
              <span>证据引用：{selectedExperience.evidence.length}</span>
              <span>源 Run：{selectedExperience.source_run_id}</span>
              <span>内容哈希：{selectedExperience.content_hash.slice(0, 20)}…</span>
            </div>
            {selectedAssessment ? (
              <div className="assessment-box">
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
                <div className="action-buttons">
                  <button type="button" className="primary-button" disabled={mutationBusy} onClick={() => void runAssessment()}>
                    {mutationBusy ? "处理中…" : "运行质量评估"}
                  </button>
                </div>
              </div>
            ) : null}
            {selectedExperience.status === "pending_review" && (
              <div className="action-panel">
                <label className="field">
                  <span>审核意见（拒绝时必填）</span>
                  <textarea rows={3} value={decisionReason} maxLength={2000} onChange={(event) => setDecisionReason(event.target.value)} placeholder="记录接受或拒绝的依据，最多 2000 字" />
                </label>
                <div className="action-buttons">
                  <button type="button" className="primary-button" disabled={mutationBusy} onClick={() => void decideExperience("accept")}>接受经验</button>
                  <button type="button" className="danger-button" disabled={mutationBusy || !decisionReason.trim()} onClick={() => void decideExperience("reject")}>拒绝经验</button>
                </div>
                <small>审核基于当前版本 v{selectedExperience.version}；若期间发生并发修改，服务端会拒绝过期操作。</small>
              </div>
            )}
            {selectedExperience.status === "accepted" && (
              <div className="action-panel">
                <label className="field">
                  <span>归档原因</span>
                  <textarea rows={3} value={archiveReason} maxLength={2000} onChange={(event) => setArchiveReason(event.target.value)} placeholder="说明为什么不再将该经验作为当前有效参考" />
                </label>
                <div className="action-buttons">
                  <button type="button" className="danger-button" disabled={mutationBusy || !archiveReason.trim()} onClick={() => void archiveExperience()}>归档经验</button>
                </div>
              </div>
            )}
            <h3 className="evidence-heading">Evidence References</h3>
            {selectedExperience.evidence.map((item) => (
              <div className="evidence-row" key={item.id}>
                <span>{item.source_type}</span>
                <code>{item.source_id}</code>
                <code>{item.source_hash.slice(0, 20)}…</code>
              </div>
            ))}
          </>
        )}
      </SideDrawer>
    </WorkbenchShell>
  );
}
