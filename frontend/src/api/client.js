// Authenticated API client. Vite proxies /api to FastAPI during development.
const BASE = import.meta.env.VITE_API_URL || "/api/v1";
export const API_BASE = BASE;
const STORE_KEY = "homingo.tokens";

export const tokens = {
  get() {
    try { return JSON.parse(localStorage.getItem(STORE_KEY)) || null; }
    catch { return null; }
  },
  set(value) { localStorage.setItem(STORE_KEY, JSON.stringify(value)); },
  clear() { localStorage.removeItem(STORE_KEY); },
};

export class ApiError extends Error {
  constructor(status, message) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

function messageFrom(data, fallback) {
  const detail = data?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail) && detail.length) return detail.map((item) => item.msg).join(". ");
  return fallback;
}

let refreshing = null;

async function refreshTokens() {
  if (refreshing) return refreshing;
  refreshing = (async () => {
    const current = tokens.get();
    if (!current?.refresh_token) return false;

    let response;
    try {
      response = await fetch(`${BASE}/auth/refresh`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ refresh_token: current.refresh_token }),
      });
    } catch {
      // A reset or short outage is not proof that the refresh token is invalid.
      // Keep it so the user can retry when the API is reachable again.
      return "unavailable";
    }

    if (response.status === 401 || response.status === 403) {
      tokens.clear();
      return false;
    }
    if (!response.ok) return "unavailable";

    try {
      const pair = await response.json();
      if (!pair?.access_token || !pair?.refresh_token) return "unavailable";
      tokens.set(pair);
      return true;
    } catch {
      return "unavailable";
    }
  })().finally(() => { refreshing = null; });
  return refreshing;
}

export async function api(path, { method = "GET", body, params, auth = true, signal } = {}) {
  const query = params
    ? `?${new URLSearchParams(Object.entries(params).filter(([, value]) => value !== undefined && value !== null && value !== "")).toString()}`
    : "";

  const send = () => {
    const headers = {};
    if (body !== undefined && !(body instanceof FormData)) headers["Content-Type"] = "application/json";
    const current = tokens.get();
    if (auth && current?.access_token) headers.Authorization = `Bearer ${current.access_token}`;
    return fetch(`${BASE}${path}${query}`, {
      method,
      headers,
      body: body === undefined ? undefined : body instanceof FormData ? body : JSON.stringify(body),
      signal,
    });
  };

  const sendSafely = async () => {
    try { return await send(); }
    catch (error) {
      if (error?.name === "AbortError") throw new ApiError(0, "The request was interrupted. Please try again.");
      throw new ApiError(0, "The connection to MeetFlow was interrupted. Check that the backend is reachable, then retry.");
    }
  };

  let response = await sendSafely();
  if (response.status === 401 && auth) {
    const refreshed = await refreshTokens();
    if (refreshed === true) response = await sendSafely();
    else if (refreshed === "unavailable") {
      throw new ApiError(0, "MeetFlow temporarily lost its connection while refreshing your session. Your saved session has been kept; retry when the backend is reachable.");
    }
  }

  if (response.status === 204) return null;
  const data = await response.json().catch(() => null);
  if (!response.ok) throw new ApiError(response.status, messageFrom(data, `Request failed (${response.status}).`));
  return data;
}

// Download a file that needs the login token (a plain link cannot send it).
export async function downloadFile(path, filename) {
  const current = tokens.get();
  let response;
  try {
    response = await fetch(`${BASE}${path}`, {
      headers: current?.access_token ? { Authorization: `Bearer ${current.access_token}` } : {},
    });
  } catch {
    throw new ApiError(0, "The connection to MeetFlow was interrupted. Try the download again.");
  }
  if (!response.ok) {
    const data = await response.json().catch(() => null);
    throw new ApiError(response.status, messageFrom(data, "Download failed."));
  }
  const url = URL.createObjectURL(await response.blob());
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  URL.revokeObjectURL(url);
}
