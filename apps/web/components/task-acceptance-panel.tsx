"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { apiJson, errorMessage, postJson } from "../lib/api";
import { Field, Notices } from "./page-parts";
import { useReasonDialog } from "./reason-dialog";
import { StatusBadge } from "./status-badge";

type ReviewDeliverable = {
  id: string;
  run_id: string;
  kind: string;
  title: string;
  content_markdown: string;
  content_hash: string;
  created_at?: string | null;
};

type ReviewExperience = {
  id: string;
  experience_type: string;
  title: string;
  summary: string;
  status: string;
  confidence: number;
  version: number;
  latest_assessment?: {
    id: string;
    score: number;
    integrity_status: string;
    scoring_policy_version: string;
  } | null;
  linked_candidate?: {
    id: string;
    status: string;
    current_revision: number;
  } | null;
};

type ReviewCapability = {
  id: string;
  code: string;
  proficiency: number;
  verified: boolean;
  status: string;
  evidence?: string | null;
};

type ApprovedPolicy = {
  version: string;
  min_occurrences: number;
  min_score: number;
};

type ReviewContext = {
  task_id: string;
  status: string;
  auto_provisioned_agent: boolean;
  draft_skill_json?: {
    code?: string;
    display_name?: string;
    revision?: number;
    feedback_incorporated?: string | null;
  } | null;
  last_review_feedback?: string | null;
  acceptance_criteria: string[];
  owner_agent?: {
    id: string;
    display_name: string;
    status: string;
    provider: string;
    model: string;
  } | null;
  deliverables: ReviewDeliverable[];
  experiences: ReviewExperience[];
  agent_capabilities: ReviewCapability[];
  approved_candidate_policies: ApprovedPolicy[];
};

type AcceptResponse = {
  task: { id: string; status: string };
  accepted_experience_ids: string[];
  calibrated_capabilities: { code: string; proficiency: number; verified: boolean }[];
  created_candidate_ids: string[];
  promotion_notes: string[];
  woken_task_ids: string[];
};

type RejectResponse = {
  task: { id: string; status: string };
  draft_skill_revision: number;
  rerun_id?: string | null;
  rerun_status?: string | null;
};

const experienceStatusLabels: Record<string, string> = {
  pending_review: "待审核",
  accepted: "已接纳",
  rejected: "已拒绝",
  archived: "已归档",
};

export function TaskAcceptancePanel({
  organizationId,
  taskId,
  onCompleted,
}: {
  organizationId: string;
  taskId: string;
  onCompleted: (message: string) => Promise<void>;
}) {
  const { open: openReason, dialog: reasonDialog } = useReasonDialog();
  const loadSeq = useRef(0);

  const [context, setContext] = useState<ReviewContext | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [selectedExpIds, setSelectedExpIds] = useState<string[]>([]);
  const [verifyCapabilities, setVerifyCapabilities] = useState(true);
  const [promoteCandidate, setPromoteCandidate] = useState(true);
  const [policyVersion, setPolicyVersion] = useState("");
  const [comment, setComment] = useState("");

  const loadContext = useCallback(async () => {
    const seq = ++loadSeq.current;
    setLoading(true);
    setError("");
    try {
      const data = await apiJson<ReviewContext>(
        `/organizations/${organizationId}/tasks/${taskId}/review-context`,
      );
      if (seq !== loadSeq.current) return;
      setContext(data);
      const pendingIds = data.experiences
        .filter((item) => item.status === "pending_review")
        .map((item) => item.id);
      setSelectedExpIds(pendingIds);
      setPolicyVersion(data.approved_candidate_policies[0]?.version || "");
    } catch (cause) {
      if (seq === loadSeq.current) {
        setError(errorMessage(cause, "加载验收上下文失败"));
      }
    } finally {
      if (seq === loadSeq.current) setLoading(false);
    }
  }, [organizationId, taskId]);

  useEffect(() => {
    setContext(null);
    setComment("");
    setSelectedExpIds([]);
    setPolicyVersion("");
    void loadContext();
    return () => {
      loadSeq.current += 1;
    };
  }, [loadContext]);

  function toggleExperience(id: string) {
    setSelectedExpIds((current) =>
      current.includes(id) ? current.filter((item) => item !== id) : [...current, id],
    );
  }

  async function handleAccept() {
    setBusy(true);
    setError("");
    try {
      const result = await postJson<AcceptResponse>(
        `/organizations/${organizationId}/tasks/${taskId}/accept`,
        {
          expected_status: "review",
          comment: comment.trim() || null,
          accept_experience_ids: selectedExpIds,
          verify_agent_capabilities: verifyCapabilities,
          promote_to_skill_candidate: promoteCandidate,
          candidate_policy_version: policyVersion || null,
        },
      );
      const summaryParts = ["任务已验收通过"];
      if (result.calibrated_capabilities.length) {
        summaryParts.push(`已校准 ${result.calibrated_capabilities.length} 项 Agent 能力`);
      }
      if (result.accepted_experience_ids.length) {
        summaryParts.push(`接纳 ${result.accepted_experience_ids.length} 条经验`);
      }
      if (result.created_candidate_ids.length) {
        summaryParts.push(`生成 ${result.created_candidate_ids.length} 个 Skill Candidate 提案`);
      }
      if (result.woken_task_ids.length) {
        summaryParts.push(`自动唤醒 ${result.woken_task_ids.length} 项下游任务`);
      }
      if (result.promotion_notes.length) {
        summaryParts.push(result.promotion_notes[0]);
      }
      await onCompleted(summaryParts.join(" · "));
    } catch (cause) {
      setError(errorMessage(cause, "验收提交失败"));
    } finally {
      setBusy(false);
    }
  }

  function handleReject() {
    openReason({
      title: "退回任务并优化能力重跑",
      description:
        "填写具体改进意见。系统会将反馈写入该任务的技能草案（自动升级版本）并立即触发下一次受控执行，Agent 将参考此反馈改进交付物。",
      confirmLabel: "退回并优化重跑",
      tone: "danger",
      reasonLabel: "验收退回意见（必填，将反馈至下一轮执行）",
      reasonPlaceholder: "例如：报告缺少竞品定价数据来源，请补充可核验表格并明确结论依据",
      onConfirm: async ({ reason }) => {
        const result = await postJson<RejectResponse>(
          `/organizations/${organizationId}/tasks/${taskId}/reject`,
          {
            expected_status: "review",
            feedback: reason,
          },
        );
        const rerunNote = result.rerun_id
          ? `已启动新一轮执行 (${result.rerun_id.slice(0, 8)})`
          : "已回到执行队列等待启动";
        await onCompleted(
          `任务已退回重跑 · 技能草案升级至 v${result.draft_skill_revision} · ${rerunNote}`,
        );
      },
    });
  }

  if (loading) {
    return <p className="muted">正在加载交付物与自动沉淀的经验上下文…</p>;
  }

  const latestDeliverable = context?.deliverables[0] || null;

  return (
    <div className="acceptance-panel">
      <Notices error={error} onClearError={() => setError("")} />

      <div className="acceptance-block">
        <div className="acceptance-block-head">
          <h4>最新交付物</h4>
          {latestDeliverable && (
            <code title={latestDeliverable.content_hash}>
              SHA-256 · {latestDeliverable.content_hash.slice(0, 14)}…
            </code>
          )}
        </div>
        {latestDeliverable ? (
          <div className="acceptance-deliverable">
            <strong>{latestDeliverable.title}</strong>
            <pre>{latestDeliverable.content_markdown}</pre>
          </div>
        ) : (
          <p className="muted">尚无结构化交付物记录，可前往「执行」页核对原始运行日志。</p>
        )}
      </div>

      <div className="acceptance-block">
        <div className="acceptance-block-head">
          <h4>执行过程中自动沉淀的经验</h4>
          <Link className="text-button" href={`/capabilities?orgId=${encodeURIComponent(organizationId)}`}>
            能力进化中心 →
          </Link>
        </div>
        {context && context.experiences.length > 0 ? (
          <div className="acceptance-exp-list">
            {context.experiences.map((exp) => {
              const isPending = exp.status === "pending_review";
              const checked = selectedExpIds.includes(exp.id);
              return (
                <label key={exp.id} className="acceptance-exp-item">
                  <input
                    type="checkbox"
                    disabled={!isPending || busy}
                    checked={isPending ? checked : exp.status === "accepted"}
                    onChange={() => toggleExperience(exp.id)}
                  />
                  <div className="acceptance-exp-copy">
                    <div className="acceptance-exp-top">
                      <strong>{exp.title}</strong>
                      <StatusBadge
                        status={exp.status}
                        label={experienceStatusLabels[exp.status] || exp.status}
                      />
                      {exp.latest_assessment && (
                        <span className="acceptance-score-chip">
                          评估 {exp.latest_assessment.score}/100
                        </span>
                      )}
                      {exp.linked_candidate && (
                        <StatusBadge
                          status={exp.linked_candidate.status}
                          label={`候选 v${exp.linked_candidate.current_revision}`}
                        />
                      )}
                    </div>
                    <small>{exp.summary}</small>
                  </div>
                </label>
              );
            })}
          </div>
        ) : (
          <p className="muted">
            后台经验提取器正在或已完成扫描（若当前无新模式沉淀，验收仍可直接校准 Agent 能力）。
          </p>
        )}
      </div>

      <div className="acceptance-block">
        <div className="acceptance-block-head">
          <h4>验收时的能力优化动作</h4>
        </div>
        <div className="acceptance-options">
          <label className="acceptance-checkbox">
            <input
              type="checkbox"
              checked={verifyCapabilities}
              disabled={busy}
              onChange={(e) => setVerifyCapabilities(e.target.checked)}
            />
            <span>
              <strong>验证并校准 Agent 能力</strong>
              <small>
                以本次交付物哈希作为可核验证据，将相关能力标记为已验证并提升熟练度（当前 Agent：
                {context?.owner_agent?.display_name || "未绑定"}）
              </small>
            </span>
          </label>
          <label className="acceptance-checkbox">
            <input
              type="checkbox"
              checked={promoteCandidate}
              disabled={busy}
              onChange={(e) => setPromoteCandidate(e.target.checked)}
            />
            <span>
              <strong>生成 Skill Candidate 提案（默认）</strong>
              <small>
                将已接纳经验按组织策略生成受控 Skill Candidate 草案，可在「能力进化」页评估与发布（不会跳过发布审批）
              </small>
            </span>
          </label>
          {promoteCandidate && context && context.approved_candidate_policies.length > 0 && (
            <Field label="候选评估策略版本">
              <select
                value={policyVersion}
                disabled={busy}
                onChange={(e) => setPolicyVersion(e.target.value)}
              >
                {context.approved_candidate_policies.map((p) => (
                  <option key={p.version} value={p.version}>
                    {p.version}（最少 {p.min_occurrences} 次观测 · 最低 {p.min_score} 分）
                  </option>
                ))}
              </select>
            </Field>
          )}
          <Field label="验收备注（可选，写入审计记录）">
            <textarea
              rows={2}
              value={comment}
              disabled={busy}
              onChange={(e) => setComment(e.target.value)}
              placeholder="例如：交付物完整满足验收标准，可固化为标准研究技能"
            />
          </Field>
        </div>
      </div>

      <div className="task-next-actions">
        <button
          type="button"
          className="primary-button"
          disabled={busy}
          onClick={() => void handleAccept()}
        >
          {busy ? "提交验收中…" : "验收通过并固化能力"}
        </button>
        <button
          type="button"
          className="secondary-button danger-outline"
          disabled={busy}
          onClick={handleReject}
        >
          退回并优化重跑
        </button>
      </div>

      {reasonDialog}
    </div>
  );
}
