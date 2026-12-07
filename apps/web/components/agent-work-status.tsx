"use client";

const statusMap: Record<string, { label: string; tone: string }> = {
  active: { label: "已启用", tone: "ready" },
  enabled: { label: "已启用", tone: "ready" },
  ready: { label: "就绪", tone: "ready" },
  idle: { label: "空闲", tone: "idle" },
  running: { label: "运行中", tone: "running" },
  busy: { label: "执行中", tone: "running" },
  working: { label: "执行中", tone: "running" },
  inactive: { label: "未启用", tone: "muted" },
  disabled: { label: "已停用", tone: "muted" },
  paused: { label: "已暂停", tone: "paused" },
  blocked: { label: "受阻", tone: "warning" },
  failed: { label: "异常", tone: "danger" },
  error: { label: "异常", tone: "danger" },
};

export function AgentWorkStatus({ status }: { status: string }) {
  const normalized = status.trim().toLowerCase();
  const config = statusMap[normalized] || { label: status || "未知", tone: "unknown" };

  return (
    <span
      className={`agent-work-status tone-${config.tone}`}
      title="来自 Agent Registry 的 status 字段；不代表实时运行心跳"
    >
      <i aria-hidden="true" />
      {config.label}
    </span>
  );
}
