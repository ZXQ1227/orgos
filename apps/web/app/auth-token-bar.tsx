"use client";

import { useEffect, useState } from "react";
import { SideDrawer } from "../components/side-drawer";
import { StatusBadge } from "../components/status-badge";

export function AuthTokenBar() {
  const [token, setToken] = useState("");
  const [mounted, setMounted] = useState(false);
  const [drawerOpen, setDrawerOpen] = useState(false);

  useEffect(() => {
    const sync = () => setToken(window.sessionStorage.getItem("orgos_access_token") || "");
    const openDrawer = () => {
      sync();
      setDrawerOpen(true);
    };
    sync();
    setMounted(true);
    window.addEventListener("orgos-auth-token-change", sync);
    window.addEventListener("orgos-open-auth-drawer", openDrawer);
    return () => {
      window.removeEventListener("orgos-auth-token-change", sync);
      window.removeEventListener("orgos-open-auth-drawer", openDrawer);
    };
  }, []);

  function update(value: string) {
    setToken(value);
    const trimmed = value.trim();
    if (trimmed) {
      window.sessionStorage.setItem("orgos_access_token", trimmed);
    } else {
      window.sessionStorage.removeItem("orgos_access_token");
    }
    window.dispatchEvent(new Event("orgos-auth-token-change"));
  }

  if (!mounted) return null;

  const hasToken = Boolean(token.trim());

  return (
    <>
      {!hasToken && (
        <div className="auth-token-bar needs-token" role="region" aria-label="API 身份配置">
          <label className="auth-token-label" htmlFor="orgos-api-token-input">
            <span className="auth-token-dot" aria-hidden="true" />
            API 身份
          </label>
          <input
            id="orgos-api-token-input"
            aria-label="OrgOS API access token"
            className="auth-token-input"
            type="password"
            autoComplete="off"
            value={token}
            onChange={(event) => update(event.target.value)}
            placeholder="粘贴身份服务签发的短时 Bearer Token"
          />
          <span className="auth-token-hint">未设置短时 Bearer Token，业务 API 将返回 401</span>
          <div className="auth-token-actions">
            <button type="button" className="secondary-button compact" onClick={() => setDrawerOpen(true)}>
              身份说明
            </button>
          </div>
        </div>
      )}

      <SideDrawer
        open={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        size="sm"
        eyebrow="API IDENTITY"
        title="API 身份令牌"
        subtitle="短时 Bearer Token 仅保存在当前浏览器标签页的 sessionStorage 中，不写入磁盘。"
        badge={
          <StatusBadge
            status={hasToken ? "verified" : "awaiting_approval"}
            label={hasToken ? "已配置" : "未配置"}
          />
        }
        footer={
          <>
            {hasToken && (
              <button
                type="button"
                className="subtle-danger"
                onClick={() => update("")}
              >
                清除令牌
              </button>
            )}
            <button type="button" className="primary-button" onClick={() => setDrawerOpen(false)}>
              完成
            </button>
          </>
        }
      >
        <section className="drawer-section">
          <h3>短时 Bearer Token</h3>
          <label className="field">
            <span>访问令牌</span>
            <input
              autoFocus
              aria-label="OrgOS API access token drawer"
              type="password"
              autoComplete="off"
              value={token}
              onChange={(event) => update(event.target.value)}
              placeholder="粘贴由身份服务签发的短时 Bearer Token"
            />
          </label>
          <small className="muted">
            {hasToken
              ? "已保存至当前会话，所有工作台请求会自动通过服务端代理附带 Authorization 头。"
              : "粘贴后立即生效，无需刷新页面。"}
          </small>
        </section>

        <section className="drawer-section">
          <h3>权限范围说明</h3>
          <p className="runtime-note">
            不同治理操作由服务端按令牌声明的组织、Agent 及权限范围校验（例如 <code>tool.grant</code>、<code>tool.registry.manage</code>、<code>tool.approve.high</code>、<code>tool.recovery.manage</code>）。前端无法绕过或提升权限。
          </p>
        </section>
      </SideDrawer>
    </>
  );
}
