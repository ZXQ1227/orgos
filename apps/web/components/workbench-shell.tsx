"use client";

import type { ReactNode } from "react";
import Link from "next/link";
import { Icon, type IconName } from "./icon";

export type NavItem = {
  href: string;
  label: string;
  icon: IconName;
};

const navGroups: ReadonlyArray<{ label: string; items: ReadonlyArray<NavItem> }> = [
  {
    label: "工作",
    items: [
      { href: "/", label: "总览", icon: "home" },
      { href: "/operations", label: "待办", icon: "inbox" },
      { href: "/planning", label: "目标与计划", icon: "target" },
      { href: "/tasks", label: "任务", icon: "clipboard-list" },
      { href: "/execution", label: "执行", icon: "play-circle" },
      { href: "/capabilities", label: "能力进化", icon: "sparkles" },
    ],
  },
  {
    label: "组织与配置",
    items: [
      { href: "/organization", label: "组织与 Agent", icon: "building" },
      { href: "/tools", label: "工具与授权", icon: "shield-check" },
    ],
  },
];

const allNavItems: ReadonlyArray<NavItem> = navGroups.flatMap((group) => group.items);

type Props = {
  activePath?: string;
  title?: string;
  workspaceSwitcher?: ReactNode;
  headerActions?: ReactNode;
  children?: ReactNode;
};

export function WorkbenchSidebar({
  activePath = "/",
  workspaceSwitcher,
}: Pick<Props, "activePath" | "workspaceSwitcher">) {
  return (
    <aside className="sidebar">
      <Link href="/" className="brand" aria-label="OrgOS 总览">
        <img src="/orgos-logo.png" alt="OrgOS" className="brand-logo" />
        <span className="brand-tag">BETA</span>
      </Link>
      {workspaceSwitcher}
      {navGroups.map((group) => (
        <div className="nav-group" key={group.label}>
          <div className="nav-label">{group.label}</div>
          <nav aria-label={group.label}>
            {group.items.map((item) => (
              <Link
                key={item.href}
                href={item.href}
                className={activePath === item.href ? "nav-item active" : "nav-item"}
                aria-current={activePath === item.href ? "page" : undefined}
              >
                <span className="nav-item-icon"><Icon name={item.icon} /></span>
                <span>{item.label}</span>
              </Link>
            ))}
          </nav>
        </div>
      ))}
      <div className="sidebar-bottom">
        <span className="status-dot" aria-hidden="true" />
        本机运行环境
        <small>OrgOS Runtime</small>
      </div>
    </aside>
  );
}

export function WorkbenchShell({ activePath = "/", title, children, workspaceSwitcher, headerActions }: Props) {
  const resolvedTitle = title || allNavItems.find((item) => item.href === activePath)?.label || "工作台";
  return (
    <div className="shell">
      <WorkbenchSidebar activePath={activePath} workspaceSwitcher={workspaceSwitcher} />
      <section className="main-panel">
        <header className="topbar">
          <div>
            <span className="breadcrumb">ORGOS / WORKSPACE /</span> {resolvedTitle}
          </div>
          <div className="topbar-right">
            <span className="workbench-topbar-label">ORGOS WORKBENCH</span>
            {headerActions}
          </div>
        </header>
        {children}
      </section>
    </div>
  );
}
