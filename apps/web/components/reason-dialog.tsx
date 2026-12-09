"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { errorMessage } from "../lib/api";

export type ReasonDialogRequest = {
  title: string;
  description?: string;
  confirmLabel: string;
  tone?: "primary" | "danger";
  /** Hide the reason field entirely (e.g. a JSON-only debug call). */
  hideReason?: boolean;
  reasonLabel?: string;
  reasonPlaceholder?: string;
  defaultReason?: string;
  /** Minimum trimmed length; mirrors the server-side `reason` validation. */
  minLength?: number;
  maxLength?: number;
  /** Optional JSON object editor, validated before submit. */
  json?: { label: string; defaultValue: string; hint?: string };
  onConfirm: (values: { reason: string; json?: Record<string, unknown> }) => Promise<void>;
};

/**
 * Replaces `window.prompt` for governance actions.
 * - Required reason with explicit min/max length.
 * - Stays open while submitting; on failure the error is shown inline and drafts are kept.
 * - Native `<dialog>`: focus trapping, Escape to close, backdrop.
 */
export function useReasonDialog() {
  const [request, setRequest] = useState<ReasonDialogRequest | null>(null);
  const open = useCallback((next: ReasonDialogRequest) => setRequest(next), []);
  const close = useCallback(() => setRequest(null), []);
  const dialog = request ? <ReasonDialog key={request.title + request.confirmLabel} request={request} onClose={close} /> : null;
  return { open, close, dialog };
}

function ReasonDialog({ request, onClose }: { request: ReasonDialogRequest; onClose: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  const [reason, setReason] = useState(request.defaultReason || "");
  const [json, setJson] = useState(request.json?.defaultValue || "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const minLength = request.minLength ?? 3;
  const maxLength = request.maxLength ?? 2000;

  useEffect(() => {
    const node = ref.current;
    if (node && !node.open) node.showModal();
    return () => { if (node?.open) node.close(); };
  }, []);

  const reasonValid = request.hideReason || reason.trim().length >= minLength;

  async function submit() {
    if (busy) return;
    if (!reasonValid) {
      setError(`请填写至少 ${minLength} 个字符的理由。`);
      return;
    }
    let parsed: Record<string, unknown> | undefined;
    if (request.json) {
      try {
        const value = JSON.parse(json);
        if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("not an object");
        parsed = value as Record<string, unknown>;
      } catch {
        setError(`${request.json.label} 必须是有效的 JSON 对象。`);
        return;
      }
    }
    setBusy(true);
    setError("");
    try {
      await request.onConfirm({ reason: reason.trim(), json: parsed });
      onClose();
    } catch (cause) {
      // Keep the operator's draft so the audit rationale is never lost on failure.
      setError(errorMessage(cause));
    } finally {
      setBusy(false);
    }
  }

  return (
    <dialog
      ref={ref}
      className="reason-dialog"
      aria-labelledby="reason-dialog-title"
      onCancel={(event) => { event.preventDefault(); if (!busy) onClose(); }}
    >
      <form method="dialog" onSubmit={(event) => { event.preventDefault(); void submit(); }}>
        <header className="reason-dialog-head">
          <h2 id="reason-dialog-title">{request.title}</h2>
          <button type="button" className="icon-button" aria-label="关闭" disabled={busy} onClick={onClose}>×</button>
        </header>
        {request.description && <p className="reason-dialog-description">{request.description}</p>}
        {error && <div className="alert error" role="alert"><span>{error}</span></div>}
        {!request.hideReason && (
          <label className="field">
            <span>{request.reasonLabel || "理由（必填）"} <small className="muted">{reason.trim().length}/{maxLength}</small></span>
            <textarea
              autoFocus
              rows={3}
              required
              minLength={minLength}
              maxLength={maxLength}
              value={reason}
              placeholder={request.reasonPlaceholder || "记录本次决策的依据，将写入审计记录"}
              onChange={(event) => setReason(event.target.value)}
            />
          </label>
        )}
        {request.json && (
          <label className="field">
            <span>{request.json.label}</span>
            <textarea
              className="mono-textarea"
              rows={6}
              value={json}
              autoFocus={request.hideReason}
              onChange={(event) => setJson(event.target.value)}
            />
            {request.json.hint && <small className="muted">{request.json.hint}</small>}
          </label>
        )}
        <footer className="reason-dialog-actions">
          <button type="button" className="secondary-button" disabled={busy} onClick={onClose}>取消</button>
          <button
            type="submit"
            className={request.tone === "danger" ? "danger-button" : "primary-button"}
            disabled={busy || !reasonValid}
          >
            {busy ? "提交中…" : request.confirmLabel}
          </button>
        </footer>
      </form>
    </dialog>
  );
}
