/**
 * REST client for /api/v1. Attaches the session's Bearer token to every call.
 * Depends on: core/auth-session.js
 */
window.SmartApi = (() => {
  const API_BASE = "/api/v1";

  function errorMessage(data, status) {
    const detail = data && typeof data === "object" ? data.detail || data.message : null;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) return detail.map((d) => d.msg || JSON.stringify(d)).join("; ");
    return `Yêu cầu thất bại (HTTP ${status})`;
  }

  /**
   * Resolves with { ok, status, data } for any HTTP status; rejects only on
   * network failure. Use when the caller needs non-2xx responses as data.
   */
  async function send(method, path, body) {
    const headers = {};
    const token = window.SmartAuth.getToken();
    if (token) headers.Authorization = `Bearer ${token}`;

    let payload;
    if (body instanceof FormData) {
      payload = body;
    } else if (body !== undefined) {
      headers["Content-Type"] = "application/json";
      payload = JSON.stringify(body);
    }

    const res = await fetch(`${API_BASE}${path}`, { method, headers, body: payload });
    const text = await res.text();
    const isJson = (res.headers.get("content-type") || "").includes("application/json");
    let data = text;
    if (isJson && text) {
      try {
        data = JSON.parse(text);
      } catch (_err) {
        data = text;
      }
    }
    if (res.status === 401 && token && !path.startsWith("/auth/login")) {
      window.SmartAuth.logout();
    }
    return { ok: res.ok, status: res.status, data };
  }

  /** Resolves with the response body; throws an Error carrying .status and .data on non-2xx. */
  async function request(method, path, body) {
    const res = await send(method, path, body);
    if (!res.ok) {
      const error = new Error(errorMessage(res.data, res.status));
      error.status = res.status;
      error.data = res.data;
      throw error;
    }
    return res.data;
  }

  return {
    send,
    get: (path) => request("GET", path),
    post: (path, body) => request("POST", path, body),
    patch: (path, body) => request("PATCH", path, body),
    delete: (path) => request("DELETE", path),
  };
})();
