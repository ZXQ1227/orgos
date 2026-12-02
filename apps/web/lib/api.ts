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
