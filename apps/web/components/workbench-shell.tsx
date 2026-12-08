"use client";

import type { ReactNode } from "react";
import Link from "next/link";
import { Icon, type IconName } from "./icon";

const homeSections: ReadonlyArray<{
  id: "overview" | "goals" | "tasks" | "organization" | "agents";
  label: string;
  icon: IconName;
}> = [
  { id: "overview", label: "公司指挥中心", icon: "home" },
  { id: "goals", label: "经营目标", icon: "target" },
  { id: "tasks", label: "任务中心", icon: "list-checks" },
  { id: "organization", label: "组织架构", icon: "building" },
  { id: "agents", label: "Agent 名册", icon: "bot" },
];

const operations: ReadonlyArray<{ href: string; label: string; icon: IconName }> = [
  { href: "/operations", label: "运营待办", icon: "inbox" },
  { href: "/capabilities", label: "能力进化中心", icon: "sparkles" },
  { href: "/planning", label: "AI 计划审批", icon: "file-check" },
  { href: "/tasks", label: "任务工作台", icon: "clipboard-list" },
  { href: "/dispatch", label: "任务调度", icon: "git-fork" },
  { href: "/execution", label: "执行控制台", icon: "play-circle" },
  { href: "/tools", label: "Tools 与 Sandbox", icon: "shield-check" },
];

type Props = {
  activePath?: string;
  activeHomeTab?: string;
  onHomeTabChange?: (tab: "overview" | "goals" | "tasks" | "organization" | "agents") => void;
  workspaceSwitcher?: ReactNode;
  headerActions?: ReactNode;
  children?: ReactNode;
};

export function WorkbenchSidebar({
  activePath = "/",
  activeHomeTab = "overview",
  onHomeTabChange,
  workspaceSwitcher,
}: Omit<Props, "children">) {
  return (
    <aside className="sidebar">
      <Link href="/" className="brand" aria-label="OrgOS 首页">
        <img src="/orgos-logo.png" alt="OrgOS" className="brand-logo" />
        <span className="brand-tag">BETA</span>
      </Link>
      {workspaceSwitcher}
      <div className="nav-group">
        <div className="nav-label">公司经营</div>
        <nav aria-label="公司经营">
          {homeSections.slice(0, 3).map((item) =>
            onHomeTabChange ? (
              <button
                type="button"
                key={item.id}
                className={activePath === "/" && activeHomeTab === item.id ? "nav-item active" : "nav-item"}
                onClick={() => onHomeTabChange(item.id)}
              >
                <span className="nav-item-icon"><Icon name={item.icon} /></span>
                <span>{item.label}</span>
              </button>
            ) : (
              <Link
                key={item.id}
                className={activePath === "/" && activeHomeTab === item.id ? "nav-item active" : "nav-item"}
                href={`/?tab=${item.id}`}
              >
                <span className="nav-item-icon"><Icon name={item.icon} /></span>
                <span>{item.label}</span>
              </Link>
            ),
          )}
        </nav>
      </div>
      <div className="nav-group">
        <div className="nav-label">组织管理</div>
        <nav aria-label="组织管理">
          {homeSections.slice(3).map((item) =>
            onHomeTabChange ? (
              <button
                type="button"
                key={item.id}
                className={activePath === "/" && activeHomeTab === item.id ? "nav-item active" : "nav-item"}
                onClick={() => onHomeTabChange(item.id)}
              >
                <span className="nav-item-icon"><Icon name={item.icon} /></span>
                <span>{item.label}</span>
              </button>
            ) : (
              <Link key={item.id} className="nav-item" href={`/?tab=${item.id}`}>
                <span className="nav-item-icon"><Icon name={item.icon} /></span>
                <span>{item.label}</span>
              </Link>
            ),
          )}
        </nav>
      </div>
      <div className="nav-group">
        <div className="nav-label">智能体运营</div>
        <nav aria-label="智能体运营">
          {operations.map((item) => (
            <Link
              key={item.href}
              href={item.href}
              className={activePath === item.href ? "nav-item active" : "nav-item"}
            >
              <span className="nav-item-icon"><Icon name={item.icon} /></span>
              <span>{item.label}</span>
            </Link>
          ))}
        </nav>
      </div>
      <div className="sidebar-bottom">
        <span className="status-dot" aria-hidden="true" />
        本机运行环境
        <small>OrgOS Runtime</small>
      </div>
    </aside>
  );
}

export function WorkbenchShell({ activePath, children, workspaceSwitcher, headerActions }: Props) {
  const title = operations.find((item) => item.href === activePath)?.label || "工作台";
  return (
    <div className="shell">
      <WorkbenchSidebar activePath={activePath} workspaceSwitcher={workspaceSwitcher} />
      <section className="main-panel">
        <header className="topbar">
          <div>
            <span className="breadcrumb">ORGOS / WORKSPACE /</span> {title}
          </div>
          <div className="topbar-right">
            <span className="workbench-topbar-label">ORGOS WORKBENCH</span>
            {headerActions}
            <Link className="text-button" href="/">返回公司指挥中心</Link>
          </div>
        </header>
        {children}
      </section>
    </div>
  );
}
