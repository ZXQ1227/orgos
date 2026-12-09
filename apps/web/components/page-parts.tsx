"use client";

import type { ReactNode } from "react";

export function PageHeader({
  eyebrow,
  title,
  detail,
  actions,
}: {
  eyebrow: string;
  title: string;
  detail: string;
  actions?: ReactNode;
}) {
  return (
    <header className="section-title">
      <div>
        <div className="eyebrow">{eyebrow}</div>
        <h1>{title}</h1>
        <p>{detail}</p>
      </div>
      {actions && <div className="page-header-actions">{actions}</div>}
    </header>
  );
}

export function Notices({
  error,
  notice,
  onClearError,
  onClearNotice,
}: {
  error?: string;
  notice?: string;
  onClearError?: () => void;
  onClearNotice?: () => void;
}) {
  return (
    <>
      {error && (
        <div className="alert error" role="alert">
          <span>{error}</span>
          {onClearError && <button type="button" aria-label="关闭提示" onClick={onClearError}>×</button>}
        </div>
      )}
      {notice && (
        <div className="alert success" role="status">
          <span>{notice}</span>
          {onClearNotice && <button type="button" aria-label="关闭提示" onClick={onClearNotice}>×</button>}
        </div>
      )}
    </>
  );
}

export function SegmentedTabs<T extends string>({
  tabs,
  value,
  onChange,
  label,
  trailing,
}: {
  tabs: ReadonlyArray<{ id: T; label: string; count?: number }>;
  value: T;
  onChange: (next: T) => void;
  label: string;
  trailing?: ReactNode;
}) {
  return (
    <div className="workbench-subnav" role="tablist" aria-label={label}>
      {tabs.map((tab) => (
        <button
          type="button"
          role="tab"
          aria-selected={value === tab.id}
          key={tab.id}
          className={value === tab.id ? "active" : ""}
          onClick={() => onChange(tab.id)}
        >
          {tab.label}
          {tab.count !== undefined && <small className="tab-count">{tab.count}</small>}
        </button>
      ))}
      {trailing && <span className="workbench-subnav-trailing">{trailing}</span>}
    </div>
  );
}

export function Field({ label, children }: { label: string; children: ReactNode }) {
  return <label className="field"><span>{label}</span>{children}</label>;
}
