"use client";

import { useEffect, useState } from "react";

export function AuthTokenBar() {
  const [token, setToken] = useState("");
  const [visible, setVisible] = useState(false);

  useEffect(() => {
    setToken(window.sessionStorage.getItem("orgos_access_token") || "");
    setVisible(true);
  }, []);

  function update(value: string) {
    setToken(value);
    if (value.trim()) window.sessionStorage.setItem("orgos_access_token", value.trim());
    else window.sessionStorage.removeItem("orgos_access_token");
    window.dispatchEvent(new Event("orgos-auth-token-change"));
  }

  if (!visible) return null;
  return (
    <div style={{display:"flex",gap:12,alignItems:"center",padding:"10px 24px",borderBottom:"1px solid var(--line, #e5e7eb)",background:"var(--panel, #fff)"}}>
      <strong style={{whiteSpace:"nowrap",fontSize:13}}>API 身份</strong>
      <input
        aria-label="OrgOS API access token"
        type="password"
        autoComplete="off"
        value={token}
        onChange={event => update(event.target.value)}
        placeholder="粘贴身份服务签发的短时 Bearer Token"
        style={{flex:1,minWidth:0,maxWidth:560,padding:"9px 12px",border:"1px solid var(--line, #d1d5db)",borderRadius:8,background:"transparent"}}
      />
      <span style={{fontSize:12,color:"var(--muted, #6b7280)"}}>{token ? "已在当前标签页保存" : "未设置，业务 API 将返回 401"}</span>
    </div>
  );
}
