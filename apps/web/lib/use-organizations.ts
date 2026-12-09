"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { apiJson, errorMessage } from "./api";

export type Organization = {
  id: string;
  name: string;
  slug?: string;
  description?: string | null;
  status?: string;
};

const STORAGE_KEY = "orgos_selected_org_id";

function readRequestedOrgId(): string {
  if (typeof window === "undefined") return "";
  return new URLSearchParams(window.location.search).get("orgId")
    || window.sessionStorage.getItem(STORAGE_KEY)
    || "";
}

/**
 * Single source of organization context for every workbench page.
 *
 * - Resolution order: `?orgId=` → last selection in this tab session → first organization.
 * - Switching organizations rewrites the URL to `?orgId=<next>` (keeping only `tab`) so
 *   detail parameters of the previous tenant (taskId, runId, recoveryCaseId…) never survive.
 * - Late responses are discarded with a monotonic request sequence.
 */
export function useOrganizations() {
  const sequence = useRef(0);
  const [organizations, setOrganizations] = useState<Organization[]>([]);
  const [orgId, setOrgIdState] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const reload = useCallback(async (preferredId?: string) => {
    const requestId = ++sequence.current;
    try {
      const rows = await apiJson<Organization[]>("/organizations");
      if (requestId !== sequence.current) return rows;
      setError("");
      setOrganizations(rows);
      setOrgIdState((current) => {
        const candidates = [preferredId, current, readRequestedOrgId()];
        const next = candidates.find((id) => id && rows.some((row) => row.id === id)) || rows[0]?.id || "";
        if (next) window.sessionStorage.setItem(STORAGE_KEY, next);
        return next;
      });
      return rows;
    } catch (cause) {
      if (requestId === sequence.current) setError(errorMessage(cause, "组织加载失败"));
      return [];
    } finally {
      if (requestId === sequence.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    void reload();
    const onTokenChange = () => { void reload(); };
    window.addEventListener("orgos-auth-token-change", onTokenChange);
    return () => window.removeEventListener("orgos-auth-token-change", onTokenChange);
  }, [reload]);

  const setOrgId = useCallback((next: string) => {
    setOrgIdState(next);
    window.sessionStorage.setItem(STORAGE_KEY, next);
    const current = new URLSearchParams(window.location.search);
    const params = new URLSearchParams({ orgId: next });
    const tab = current.get("tab");
    if (tab) params.set("tab", tab);
    window.history.replaceState(null, "", `${window.location.pathname}?${params}`);
  }, []);

  return { organizations, orgId, setOrgId, loading, error, reload };
}

/** Reads a query parameter once on the client (pages are client components rendered without SSR data). */
export function readQueryParam(name: string): string {
  if (typeof window === "undefined") return "";
  return new URLSearchParams(window.location.search).get(name) || "";
}

/** Replace selected query parameters without navigation; `null` removes a key. */
export function patchQuery(patch: Record<string, string | null>) {
  const params = new URLSearchParams(window.location.search);
  for (const [key, value] of Object.entries(patch)) {
    if (value === null || value === "") params.delete(key);
    else params.set(key, value);
  }
  const query = params.toString();
  window.history.replaceState(null, "", `${window.location.pathname}${query ? `?${query}` : ""}`);
}
