"use client";

import type { ReactNode } from "react";
import { useEffect, useState } from "react";
import Link from "next/link";
import { Icon, type IconName } from "./icon";

export type NavItem = {
  href: string;
  label: string;
  icon: IconName;
  matchPaths?: ReadonlyArray<string>;
};

const navGroups: ReadonlyArray<{ label: string; items: ReadonlyArray<NavItem> }> = [
  {
    label: "工作台",
    items: [
      {
        href: "/",
        label: "指挥台",
        icon: "target",
        matchPaths: ["/", "/planning", "/tasks", "/execution"],
      },
      {
        href: "/inbox",
        label: "需我处理",
        icon: "inbox",
        matchPaths: ["/inbox", "/operations"],
      },
      {
        href: "/team",
        label: "AI 团队",
        icon: "bot",
        matchPaths: ["/team", "/organization", "/capabilities"],
      },
    ],
  },
  {
    label: "系统",
    items: [
      {
        href: "/settings",
        label: "系统与治理",
        icon: "shield-check",
        matchPaths: ["/settings", "/tools"],
      },
    ],
  },
];

const allNavItems: ReadonlyArray<NavItem> = navGroups.flatMap((group) => group.items);

type Props = {
  activePath?: string;
  title?: string;
  inboxCount?: number | null;
  workspaceSwitcher?: ReactNode;
  headerActions?: ReactNode;
  children?: ReactNode;
};

function isNavItemActive(item: NavItem, activePath: string): boolean {
  if (item.href === activePath) return true;
  return Boolean(item.matchPaths?.includes(activePath));
}

export function WorkbenchSidebar({
  activePath = "/",
  inboxCount,
  workspaceSwitcher,
}: Pick<Props, "activePath" | "inboxCount" | "workspaceSwitcher">) {
  return (
    <aside className="sidebar">
      <Link href="/" className="brand" aria-label="OrgOS 指挥台">
        <img src="/orgos-logo.png" alt="OrgOS" className="brand-logo" />
        <span className="brand-tag">AUTOPILOT</span>
      </Link>
      {workspaceSwitcher}
      {navGroups.map((group) => (
        <div className="nav-group" key={group.label}>
          <div className="nav-label">{group.label}</div>
          <nav aria-label={group.label}>
            {group.items.map((item) => {
              const active = isNavItemActive(item, activePath);
              const showBadge = item.href === "/inbox" && typeof inboxCount === "number" && inboxCount > 0;
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  className={active ? "nav-item active" : "nav-item"}
                  aria-current={active ? "page" : undefined}
                >
                  <span className="nav-item-icon"><Icon name={item.icon} /></span>
                  <span className="nav-item-text">{item.label}</span>
                  {showBadge && <span className="nav-badge">{inboxCount > 99 ? "99+" : inboxCount}</span>}
                </Link>
              );
            })}
          </nav>
        </div>
      ))}
      <div className="sidebar-bottom">
        <span className="status-dot" aria-hidden="true" />
        本机运行环境
        <small>OrgOS Autopilot</small>
      </div>
    </aside>
  );
}

function ApiIdentityTrigger() {
  const [hasToken, setHasToken] = useState(false);

  useEffect(() => {
    const sync = () => setHasToken(Boolean((window.sessionStorage.getItem("orgos_access_token") || "").trim()));
    sync();
    window.addEventListener("orgos-auth-token-change", sync);
    return () => window.removeEventListener("orgos-auth-token-change", sync);
  }, []);

  return (
    <button
      type="button"
      className={hasToken ? "api-status-chip" : "api-status-chip missing"}
      onClick={() => window.dispatchEvent(new Event("orgos-open-auth-drawer"))}
      title="查看或更换短时 API Bearer Token"
    >
      <span className={hasToken ? "auth-token-dot configured" : "auth-token-dot"} aria-hidden="true" />
      <span>{hasToken ? "API 身份" : "未配置令牌"}</span>
    </button>
  );
}

export function WorkbenchShell({
  activePath = "/",
  title,
  inboxCount,
  children,
  workspaceSwitcher,
  headerActions,
}: Props) {
  const resolvedTitle =
    title
    || allNavItems.find((item) => isNavItemActive(item, activePath))?.label
    || "指挥台";
  return (
    <div className="shell">
      <WorkbenchSidebar
        activePath={activePath}
        inboxCount={inboxCount}
        workspaceSwitcher={workspaceSwitcher}
      />
      <section className="main-panel">
        <header className="topbar">
          <div>
            <span className="breadcrumb">ORGOS /</span> {resolvedTitle}
          </div>
          <div className="topbar-right">
            <ApiIdentityTrigger />
            {headerActions}
          </div>
        </header>
        {children}
      </section>
    </div>
  );
}
