"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { apiFetch, formatApiError } from "../lib/api";
import { StatusBadge } from "./status-badge";

type Evaluation = {
  id: string;
  status: string;
  candidate_revision: number;
  result_hash: string | null;
  created_at: string;
  completed_at: string | null;
};
type Report = {
  id: string;
  report_hash: string;
  report_json: {
    summary: { total: number; passed: number; failed: number };
    evaluation: {
      status: string;
      suite_version: string;
      attempt_count: number;
      result: { reason_code?: string };
    };
    revision_diff: {
      base_revision: number | null;
      target_revision: number;
      changes: Array<Record<string, unknown>>;
    };
    checks: Array<{ key: string; status: string; diagnostic_code: string }>;
    source_provenance: {
      experience_version: number;
      experience_content_hash: string;
      assessment_hash: string;
      candidate_policy_version: string;
    };
    limitations: string[];
  };
};
type Review = { decision: string; reason: string | null; created_at: string };

class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function request<T>(path: string, method: "GET" | "POST", payload?: unknown): Promise<T> {
  const response = await apiFetch(`/api/orgos/api/v1${path}`, {
    method,
    cache: method === "GET" ? "no-store" : undefined,
    headers: payload ? { "Content-Type": "application/json" } : undefined,
    body: payload ? JSON.stringify(payload) : undefined,
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new ApiError(response.status, formatApiError(body.detail, response.status));
  return body as T;
}

export function CandidateEvaluationPanel({
  organizationId,
  candidateId,
  revision,
  candidateStatus,
}: {
  organizationId: string;
  candidateId: string;
  revision: number;
  candidateStatus: string;
}) {
  const [evaluations, setEvaluations] = useState<Evaluation[]>([]);
  const [selectedId, setSelectedId] = useState("");
  const [report, setReport] = useState<Report | null>(null);
  const [review, setReview] = useState<Review | null>(null);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [reportNotGenerated, setReportNotGenerated] = useState(false);
  const [snapshotRefresh, setSnapshotRefresh] = useState(0);
  const loadSeqRef = useRef(0);

  const base = `/organizations/${organizationId}/skill-candidates/${candidateId}`;
  const load = useCallback(async () => {
    const seq = ++loadSeqRef.current;
    setError("");
    try {
      const rows = await request<Evaluation[]>(`${base}/evaluations?limit=20`, "GET");
      if (seq !== loadSeqRef.current) return;
      setEvaluations(rows);
      setSelectedId((prev) => (rows.some((item) => item.id === prev) ? prev : rows[0]?.id || ""));
      setSnapshotRefresh((value) => value + 1);
    } catch (cause) {
      if (seq !== loadSeqRef.current) return;
      setError(cause instanceof Error ? cause.message : "评估记录读取失败");
    }
  }, [base]);

  useEffect(() => {
    setEvaluations([]);
    setSelectedId("");
    setReport(null);
    setReview(null);
    setReason("");
    setError("");
    setReportNotGenerated(false);
    void load();
  }, [base, load]);

  useEffect(() => {
    if (!selectedId) {
      setReport(null);
      setReview(null);
      setReportNotGenerated(false);
      return;
    }
    let active = true;
    const loadSnapshot = async () => {
      try {
        const [reportResult, reviewResult] = await Promise.allSettled([
          request<Report>(`${base}/evaluations/${selectedId}/report`, "GET"),
          request<Review | null>(`${base}/evaluations/${selectedId}/review`, "GET"),
        ]);
        if (!active) return;
        if (reportResult.status === "fulfilled") {
          setReport(reportResult.value);
          setReportNotGenerated(false);
        } else {
          setReport(null);
          setReportNotGenerated(
            reportResult.reason instanceof ApiError && reportResult.reason.status === 404
          );
        }
        setReview(reviewResult.status === "fulfilled" ? reviewResult.value : null);
      } catch {
        if (active) {
          setReport(null);
          setReview(null);
          setReportNotGenerated(false);
        }
      }
    };
    void loadSnapshot();
    return () => { active = false; };
  }, [base, selectedId, snapshotRefresh]);

  const generateReport = async () => {
    if (!selectedId) return;
    setBusy(true);
    setError("");
    try {
      const created = await request<Report>(`${base}/evaluations/${selectedId}/report`, "POST");
      setReport(created);
      setReportNotGenerated(false);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "生成评估报告失败");
    } finally {
      setBusy(false);
    }
  };

  const startEvaluation = async () => {
    setBusy(true);
    setError("");
    try {
      await request<Evaluation>(`${base}/evaluations`, "POST", {
        expected_revision: revision,
        idempotency_key: `candidate-eval-${crypto.randomUUID()}`,
      });
      await load();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "启动评估失败");
    } finally {
      setBusy(false);
    }
  };

  const submitDecision = async (decision: "approved_for_release" | "changes_requested" | "rejected") => {
    if (!selectedId || !report) return;
    if (decision !== "approved_for_release" && !reason.trim()) {
      setError("请填写变更要求或拒绝原因。");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const saved = await request<Review>(`${base}/evaluations/${selectedId}/review`, "POST", {
        decision,
        reason: reason.trim() || undefined,
        expected_revision: selected?.candidate_revision ?? revision,
        expected_report_hash: report.report_hash,
        idempotency_key: `candidate-review-${crypto.randomUUID()}`,
      });
      setReview(saved);
      setReason("");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "最终审核失败");
    } finally {
      setBusy(false);
    }
  };

  const selected = evaluations.find((item) => item.id === selectedId);
  return (
    <div className="action-panel">
      <div className="record-top">
        <strong>Evaluation · P3.4.3 / Human Review · P3.4.4</strong>
        <StatusBadge status={selected?.status || "draft"} label={selected?.status || "尚未评估"} />
      </div>
      <div className="action-buttons">
        <button type="button" className="secondary-button compact" disabled={busy} onClick={() => void load()}>刷新评估记录</button>
        {candidateStatus === "approved_for_evaluation" && (
          <button type="button" className="primary-button compact" disabled={busy} onClick={() => void startEvaluation()}>
            {busy ? "处理中…" : "启动新版本评估"}
          </button>
        )}
      </div>
      {evaluations.length > 0 && (
        <label className="field">
          <span>评估记录</span>
          <select value={selectedId} onChange={(event) => setSelectedId(event.target.value)}>
            {evaluations.map((item) => (
              <option key={item.id} value={item.id}>
                {item.status} · r{item.candidate_revision} · {new Date(item.created_at).toLocaleString()}
              </option>
            ))}
          </select>
        </label>
      )}
      {!report && reportNotGenerated && selected && ["passed", "failed", "inconclusive", "invalidated"].includes(selected.status) && (
        <div className="action-buttons">
          <button type="button" className="primary-button compact" disabled={busy} onClick={() => void generateReport()}>
            {busy ? "生成中…" : "生成不可变评估报告"}
          </button>
        </div>
      )}
      {report && (
        <>
          <div className="assessment-box">
            <strong>评估报告：{report.report_json.summary.passed}/{report.report_json.summary.total} 项通过</strong>
            <span>失败项：{report.report_json.summary.failed}</span>
            <span>Suite：{report.report_json.evaluation.suite_version}</span>
            {report.report_json.evaluation.result.reason_code && (
              <span>诊断：{report.report_json.evaluation.result.reason_code}</span>
            )}
            <small className="hash">Report hash · {report.report_hash}</small>
            <small>
              来源 Experience v{report.report_json.source_provenance.experience_version}
              · Assessment {report.report_json.source_provenance.assessment_hash.slice(0, 12)}…
              · Policy {report.report_json.source_provenance.candidate_policy_version}
            </small>
          </div>
          <div>
            <strong>检查明细</strong>
            <ul>
              {report.report_json.checks.map((check) => (
                <li key={check.key}>{check.key} · {check.status} · {check.diagnostic_code}</li>
              ))}
            </ul>
          </div>
          <div>
            <strong>
              Revision Diff · r{report.report_json.revision_diff.base_revision ?? "初始"} →{" "}
              r{report.report_json.revision_diff.target_revision}
            </strong>
            {report.report_json.revision_diff.changes.length ? (
              <ul>
                {report.report_json.revision_diff.changes.map((change, index) => (
                  <li key={index}>
                    <code>{String(change.path)}</code> · {String(change.change)}
                    {change.before !== undefined && (
                      <pre>{JSON.stringify(change.before, null, 2)}</pre>
                    )}
                    {change.after !== undefined && (
                      <pre>{JSON.stringify(change.after, null, 2)}</pre>
                    )}
                  </li>
                ))}
              </ul>
            ) : <p>初始版本，无前序版本差异。</p>}
          </div>
          <small>限制：自动化评估不证明自由文本指令的语义质量，也未执行 Candidate 或任何 Tool。</small>
          {review ? (
            <div className="assessment-box">
              <strong>最终人工决定：{review.decision}</strong>
              <span>{review.reason || "Reviewer 已批准进入 P3.5 Release 准备流程。"}</span>
              <small>{new Date(review.created_at).toLocaleString()}</small>
            </div>
          ) : (
            <div className="action-panel">
              <p>仅允许与作者不同、持有有效显式授权的 Reviewer 提交最终决定。批准仅进入 P3.5，不会发布 Skill。</p>
              <label className="field"><span>审核意见（变更要求或拒绝时必填）</span>
                <textarea
                  rows={3}
                  value={reason}
                  onChange={(event) => setReason(event.target.value)}
                  maxLength={4000}
                />
              </label>
              <div className="action-buttons">
                <button
                  type="button"
                  className="primary-button compact"
                  disabled={busy || selected?.status !== "passed"}
                  onClick={() => void submitDecision("approved_for_release")}
                >
                  批准进入 P3.5
                </button>
                <button
                  type="button"
                  className="secondary-button compact"
                  disabled={busy || !reason.trim()}
                  onClick={() => void submitDecision("changes_requested")}
                >
                  要求修改
                </button>
                <button
                  type="button"
                  className="danger-button compact"
                  disabled={busy || !reason.trim()}
                  onClick={() => void submitDecision("rejected")}
                >
                  拒绝
                </button>
              </div>
            </div>
          )}
        </>
      )}
      {error && <div className="alert error" role="alert"><span>{error}</span></div>}
    </div>
  );
}
