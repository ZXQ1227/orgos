"use client";

import { useEffect, useRef, useState } from "react";
import { apiJson, errorMessage, postJson } from "../lib/api";
import { Field } from "./page-parts";
import { StatusBadge } from "./status-badge";

type Candidate = {
  agent_id: string;
  display_name: string;
  role_name: string;
  eligible: boolean;
  score: number;
  reasons: string[];
  capability_score: number;
  capacity_score: number;
  active_load: number;
  max_concurrency: number;
  remaining_capacity: number;
  risk_ceiling: string;
  status: string;
  dispatch_enabled: boolean;
};

type Proposal = {
  id: string;
  task_id: string;
  status: string;
  strategy_version: string;
  candidate_snapshot: Candidate[];
  selected_agent_id?: string | null;
  decision_reason?: string | null;
};

const riskLabel: Record<string, string> = {
  low: "低风险",
  medium: "中风险",
  high: "高风险",
  critical: "关键风险",
};

function reasonLabel(reason: string) {
  if (reason.startsWith("missing_verified_capability:")) return `缺少已验证能力：${reason.split(":")[1]}`;
  if (reason.startsWith("matched_capabilities:")) return `能力匹配：${reason.split(":")[1]}`;
  if (reason.startsWith("available_capacity:")) return `剩余并发：${reason.split(":")[1]}`;
  const labels: Record<string, string> = {
    agent_not_available: "Agent 当前不可用",
    dispatch_disabled: "已关闭任务分派",
    role_mismatch: "岗位不匹配",
    capacity_exhausted: "并发容量已满",
    risk_ceiling_insufficient: "岗位风险上限不足",
  };
  return labels[reason] || reason;
}

export function DispatchPanel({
  organizationId,
  taskId,
  agentNameById,
  onDispatched,
}: {
  organizationId: string;
  taskId: string;
  agentNameById: Map<string, string>;
  onDispatched: (message: string) => Promise<void>;
}) {
  const loadSeq = useRef(0);
  const [proposal, setProposal] = useState<Proposal | null>(null);
  const [selectedAgentId, setSelectedAgentId] = useState("");
  const [reason, setReason] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    const seq = ++loadSeq.current;
    setProposal(null);
    setSelectedAgentId("");
    setReason("");
    setError("");
    setLoading(true);
    apiJson<Proposal | null>(`/organizations/${organizationId}/dispatch/tasks/${taskId}/recommendation`)
      .then((existing) => {
        if (seq !== loadSeq.current) return;
        setProposal(existing);
        const firstEligible = existing?.candidate_snapshot.find((c) => c.eligible);
        if (firstEligible) setSelectedAgentId(firstEligible.agent_id);
      })
      .catch((cause) => {
        if (seq === loadSeq.current) setError(errorMessage(cause, "读取历史分派建议失败"));
      })
      .finally(() => {
        if (seq === loadSeq.current) setLoading(false);
      });
  }, [organizationId, taskId]);

  async function generateRecommendation() {
    setBusy(true);
    setError("");
    try {
      const next = await postJson<Proposal>(`/organizations/${organizationId}/dispatch/recommendations`, {
        task_id: taskId,
      });
      setProposal(next);
      const firstEligible = next.candidate_snapshot.find((c) => c.eligible);
      setSelectedAgentId(firstEligible?.agent_id || "");
    } catch (cause) {
      setError(errorMessage(cause, "生成候选分派失败"));
    } finally {
      setBusy(false);
    }
  }

  async function confirmDispatch() {
    if (!proposal || !selectedAgentId) return;
    setBusy(true);
    setError("");
    try {
      await postJson(`/organizations/${organizationId}/dispatch/recommendations/${proposal.id}/confirm`, {
        agent_id: selectedAgentId,
        reason: reason.trim() || null,
      });
      setProposal(null);
      setReason("");
      await onDispatched("任务分派已确认，任务已进入待执行，可直接创建执行");
    } catch (cause) {
      setError(errorMessage(cause, "确认分派失败"));
    } finally {
      setBusy(false);
    }
  }

  const firstEligibleId = proposal?.candidate_snapshot.find((c) => c.eligible)?.agent_id;
  const requiresReason = Boolean(selectedAgentId && firstEligibleId && selectedAgentId !== firstEligibleId);
  const hasEligible = Boolean(proposal?.candidate_snapshot.some((c) => c.eligible));

  return (
    <div className="inline-dispatch-panel">
      <div className="task-next-actions">
        <button type="button" className="primary-button compact" disabled={busy} onClick={() => void generateRecommendation()}>
          {busy ? "计算中…" : proposal ? "重新生成候选分派" : "生成候选分派"}
        </button>
        {loading && <small className="muted">正在检查已有分派建议…</small>}
      </div>

      {error && <div className="alert error" role="alert"><span>{error}</span></div>}

      {proposal && (
        <div className="proposal-panel">
          <div className="proposal-title">
            <div>
              <strong>候选 Agent 排名</strong>
              <small>策略 {proposal.strategy_version} · 已保存候选快照（仅供参考，需人工确认）</small>
            </div>
            <StatusBadge
              status={proposal.status === "no_candidate" ? "blocked" : "pending_review"}
              label={proposal.status === "no_candidate" ? "无合格候选" : "等待人工确认"}
            />
          </div>

          {proposal.candidate_snapshot.map((candidate, index) => (
            <div className={`candidate-row ${candidate.eligible ? "eligible" : "ineligible"}`} key={candidate.agent_id}>
              <label className="candidate-pick">
                <input
                  type="radio"
                  name={`dispatch-${proposal.id}`}
                  disabled={!candidate.eligible}
                  checked={selectedAgentId === candidate.agent_id}
                  onChange={() => setSelectedAgentId(candidate.agent_id)}
                />
              </label>
              <div className="candidate-info">
                <div className="candidate-name">
                  <strong>{index + 1}. {candidate.display_name || agentNameById.get(candidate.agent_id) || "Agent"}</strong>
                  <StatusBadge
                    status={candidate.eligible ? "verified" : "blocked"}
                    label={candidate.eligible ? "符合条件" : "不符合条件"}
                  />
                </div>
                <small>
                  {candidate.role_name || "岗位"} · {candidate.status} · 风险上限 {riskLabel[candidate.risk_ceiling] || candidate.risk_ceiling}
                </small>
                <div className="candidate-stats">
                  <span>综合 {Math.round(candidate.score)} 分</span>
                  <span>能力 {Math.round(candidate.capability_score * 100)}%</span>
                  <span>容量 {candidate.active_load}/{candidate.max_concurrency} · 剩余 {candidate.remaining_capacity}</span>
                </div>
                <div className="candidate-reasons">
                  {candidate.reasons.map((item, idx) => <span key={idx}>{reasonLabel(item)}</span>)}
                </div>
              </div>
            </div>
          ))}

          {hasEligible && (
            <div className="confirm-box">
              <Field label={requiresReason ? "选择理由（偏离第一推荐时必填）" : "选择理由（可选）"}>
                <input
                  value={reason}
                  maxLength={2000}
                  onChange={(e) => setReason(e.target.value)}
                  placeholder="说明选择该 Agent 的依据"
                />
              </Field>
              <button
                type="button"
                className="primary-button"
                disabled={busy || !selectedAgentId || (requiresReason && !reason.trim())}
                onClick={() => void confirmDispatch()}
              >
                {busy ? "确认中…" : "确认分派"}
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
