export async function apiFetch(input: RequestInfo | URL, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  if (!headers.has("authorization") && typeof window !== "undefined") {
    const token = window.sessionStorage.getItem("orgos_access_token");
    if (token) headers.set("authorization", `Bearer ${token}`);
  }
  if (!headers.has("content-type") && init.body && !(init.body instanceof FormData)) {
    headers.set("content-type", "application/json");
  }
  return fetch(input, { ...init, headers });
}

export function formatApiError(detail: unknown, status: number): string {
  const raw = typeof detail === "string" ? detail.trim() : "";
  if (status === 401) {
    if (!raw || /bearer token is required/i.test(raw)) {
      return "请先在顶部「API 身份」栏粘贴短时 Bearer Token，再访问业务数据。";
    }
    if (/expired/i.test(raw)) {
      return "当前 API Bearer Token 已过期，请在顶部「API 身份」栏更新后重试。";
    }
    if (/signature|malformed|invalid/i.test(raw)) {
      return "API Bearer Token 无效或格式错误，请重新粘贴由身份服务签发的短时 Token。";
    }
    return `身份验证失败（401）：${raw}`;
  }
  if (status === 403 && !raw) {
    return "当前身份缺少执行该操作的权限（403）。";
  }
  if (status === 409) {
    return `记录已被其他操作或系统更新，当前页面状态已过期，请重新加载最新状态后再核对提交。${raw ? `（${raw}）` : ""}`;
  }
  if (status === 503 && /OrgOS API is unavailable/i.test(raw)) {
    return "本地 OrgOS API 服务（端口 8000）暂未就绪，请检查服务诊断日志或点击底部「重建更新」。";
  }
  return raw || `请求失败 (${status})`;
}

/** Error raised by {@link apiJson}; keeps the HTTP status so callers can special-case 409/403. */
export class ApiError extends Error {
  readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

/**
 * Shared JSON client for the authenticated OrgOS proxy (`/api/orgos/api/v1`).
 * Every page uses this instead of a locally duplicated `api()` helper.
 */
export async function apiJson<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await apiFetch(`/api/orgos/api/v1${path}`, { cache: "no-store", ...init });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new ApiError(formatApiError(body.detail, response.status), response.status);
  return body as T;
}

export function postJson<T>(path: string, payload?: unknown, method: "POST" | "PUT" | "PATCH" = "POST"): Promise<T> {
  return apiJson<T>(path, { method, body: payload === undefined ? "{}" : JSON.stringify(payload) });
}

export function errorMessage(cause: unknown, fallback = "操作失败"): string {
  return cause instanceof Error && cause.message ? cause.message : fallback;
}
