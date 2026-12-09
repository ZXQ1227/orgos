"use client";

export type BadgeTone =
  | "success"
  | "info"
  | "warning"
  | "warning-strong"
  | "danger"
  | "retry"
  | "neutral";

const statusToneMap: Record<string, BadgeTone> = {
  // Success
  done: "success",
  completed: "success",
  active: "success",
  ready: "success",
  accepted: "success",
  approved: "success",
  approved_for_release: "success",
  passed: "success",
  verified: "success",
  low: "success",
  normal: "success",
  // Info
  running: "info",
  in_progress: "info",
  approved_for_evaluation: "info",
  evaluated: "info",
  medium: "info",
  // Warning
  awaiting_approval: "warning",
  queued: "warning",
  pending_review: "warning",
  in_review: "warning",
  review: "warning",
  paused: "warning",
  changes_requested: "warning",
  high: "warning",
  // Strong warning (truthful ambiguous outcome or human intervention required — never red)
  needs_attention: "warning-strong",
  unknown_outcome: "warning-strong",
  inconclusive: "warning-strong",
  // Danger
  failed: "danger",
  blocked: "danger",
  rejected: "danger",
  revoked: "danger",
  invalidated: "danger",
  critical: "danger",
  // Retry / transition
  retry_wait: "retry",
  superseded: "retry",
  deprecated: "retry",
  // Neutral
  backlog: "neutral",
  draft: "neutral",
  cancelled: "neutral",
  archived: "neutral",
  withdrawn: "neutral",
  inactive: "neutral",
  disabled: "neutral",
  idle: "neutral",
};

export function resolveStatusTone(status?: string | null): BadgeTone {
  if (!status) return "neutral";
  return statusToneMap[status] || "neutral";
}

export function StatusBadge({
  status,
  label,
  tone,
  dot = false,
}: {
  status?: string | null;
  label: string;
  tone?: BadgeTone;
  dot?: boolean;
}) {
  const resolved = tone || resolveStatusTone(status);
  return (
    <span className={`status-badge tone-${resolved}`}>
      {dot && <span className="status-badge-dot" aria-hidden="true" />}
      {label}
    </span>
  );
}
