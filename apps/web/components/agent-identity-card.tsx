"use client";

import { AgentWorkStatus } from "./agent-work-status";

type Props = {
  name: string;
  roleName: string;
  departmentName?: string;
  responsibility?: string;
  riskCeiling?: string;
  provider?: string | null;
  model?: string | null;
  status: string;
  capabilities: Array<{ id: string; code: string; proficiency: number; verified: boolean; status: string; evidence?: string | null }>;
  capabilityLoadError?: boolean;
  capabilityLoading?: boolean;
};

const riskLabels: Record<string, string> = {
  low: "低风险",
  medium: "中风险",
  high: "高风险",
  critical: "关键风险",
};

function responsibilityTags(value?: string) {
  return (value || "")
    .split(/[、，,；;。/|]+/)
    .map((item) => item.trim())
    .filter(Boolean)
    .slice(0, 4);
}

export function AgentIdentityCard({
  name,
  roleName,
  departmentName,
  responsibility,
  riskCeiling,
  provider,
  model,
  status,
  capabilities,
  capabilityLoadError = false,
  capabilityLoading = false,
}: Props) {
  const tags = responsibilityTags(responsibility);

  return (
    <article className="agent-identity-card">
      <div className="agent-identity-top">
        <div className="agent-identity-avatar" aria-hidden="true">{name.trim().slice(0, 1).toUpperCase() || "A"}</div>
        <div className="agent-identity-heading">
          <h2>{name}</h2>
          <div className="agent-identity-role">{roleName}</div>
          {departmentName && <div className="agent-identity-department">{departmentName}</div>}
        </div>
        <AgentWorkStatus status={status} />
      </div>
      <div className="agent-identity-meta">
        <span>{provider || "Provider 未配置"}{model ? ` · ${model}` : ""}</span>
        {riskCeiling && <span className={`risk-tag risk-${riskCeiling.toLowerCase()}`}>{riskLabels[riskCeiling.toLowerCase()] || riskCeiling}</span>}
      </div>
      {tags.length > 0 && (
        <div className="agent-identity-capabilities">
          <span className="agent-identity-label">岗位职责</span>
          <div className="agent-capability-tags">{tags.map((tag) => <span className="agent-capability-tag" key={tag}>{tag}</span>)}</div>
        </div>
      )}
      <div className="agent-identity-capabilities">
        <div className="agent-identity-capability-heading"><span className="agent-identity-label">已登记能力</span><a href="/organization?tab=agents">管理与验证 →</a></div>
        {capabilityLoadError ? <div className="agent-capability-error">能力数据暂时无法加载，请稍后刷新</div> : capabilityLoading ? <div className="agent-capability-empty">能力记录加载中…</div> : capabilities.length ? <div className="agent-capability-tags">{capabilities.map((capability) => (
          <span className={`agent-capability-tag ${capability.verified && capability.status === "active" ? "capability-verified" : capability.status !== "active" ? "capability-inactive" : "capability-pending"}`} key={capability.id} title={capability.evidence || "暂无能力证据"}>
            {capability.code}<span className="capability-proficiency">{capability.proficiency}/5</span>{capability.verified && capability.status === "active" ? "已验证" : capability.status !== "active" ? "已停用" : "待验证"}
          </span>
        ))}</div> : <div className="agent-capability-empty">尚未登记结构化能力</div>}
      </div>
      <p className="agent-identity-footnote">能力状态来自 Agent Capability Registry；只有有效且已验证的能力参与任务分派</p>
    </article>
  );
}
