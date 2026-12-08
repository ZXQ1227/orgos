"use client";

import { useEffect, useState } from "react";

export function AuthTokenBar() {
  const [token, setToken] = useState("");
  const [mounted, setMounted] = useState(false);
  const [editing, setEditing] = useState(false);

  useEffect(() => {
    const saved = window.sessionStorage.getItem("orgos_access_token") || "";
    setToken(saved);
    setEditing(!saved);
    setMounted(true);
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

  function clearToken() {
    update("");
    setEditing(true);
  }

  if (!mounted) return null;

  const hasToken = Boolean(token.trim());
  if (hasToken && !editing) {
    return (
      <div className="auth-token-bar compact" role="region" aria-label="API 身份状态">
        <span className="auth-token-label">
          <span className="auth-token-dot configured" aria-hidden="true" />
          API 身份已就绪
        </span>
        <span className="auth-token-hint">已在当前会话保存短时 Bearer Token</span>
        <div className="auth-token-actions">
          <button
            type="button"
            className="secondary-button compact"
            onClick={() => setEditing(true)}
          >
            更换 Token
          </button>
          <button
            type="button"
            className="text-button"
            onClick={clearToken}
          >
            清除
          </button>
        </div>
      </div>
    );
  }

  return (
    <div
      className={hasToken ? "auth-token-bar" : "auth-token-bar needs-token"}
      role="region"
      aria-label="API 身份配置"
    >
      <label className="auth-token-label" htmlFor="orgos-api-token-input">
        <span className={hasToken ? "auth-token-dot configured" : "auth-token-dot"} aria-hidden="true" />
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
      <span className="auth-token-hint">
        {hasToken ? "已保存至当前会话" : "未设置短时 Bearer Token，业务 API 将返回 401"}
      </span>
      {hasToken && (
        <div className="auth-token-actions">
          <button
            type="button"
            className="secondary-button compact"
            onClick={() => setEditing(false)}
          >
            收起
          </button>
        </div>
      )}
    </div>
  );
}
