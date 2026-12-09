// One place for every call to the PharmaMesh+ backend.
const ENV_URL = import.meta.env && import.meta.env.VITE_API_URL;
const IS_TEST = import.meta.env && import.meta.env.MODE === "test";
const BASE = ENV_URL || (IS_TEST ? "http://127.0.0.1:8000" : "/api");

// In browser dev/prod, authentication uses HttpOnly SameSite cookies via the same-origin /api proxy
// (zero tokens stored in localStorage/sessionStorage). In jsdom tests, an in-memory fallback is used.
let inMemoryTestToken = "";
let onUnauthorized = null;

export function setUnauthorizedHandler(fn) {
  onUnauthorized = fn;
}

export function getAuthToken() {
  return IS_TEST ? inMemoryTestToken : "";
}

export function setAuthToken(token) {
  if (IS_TEST) {
    inMemoryTestToken = token || "";
  }
}

export class ApiError extends Error {
  constructor(message, status, data) {
    super(message);
    this.status = status;
    this.data = data;
  }
}

async function request(path, { method = "GET", body, auth = true } = {}) {
  const headers = {
    "Content-Type": "application/json",
    "X-Requested-With": "PharmaMesh",
  };
  if (IS_TEST && auth && inMemoryTestToken) {
    headers.Authorization = `Bearer ${inMemoryTestToken}`;
  }

  let res;
  try {
    res = await fetch(BASE + path, {
      method,
      credentials: "include",
      headers,
      body: body ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new ApiError("Cannot reach the backend. Is it running at " + BASE + " ?", 0, null);
  }
  let data = null;
  try { data = await res.json(); } catch { /* empty body */ }
  if (!res.ok) {
    let msg = `Request failed (${res.status})`;
    if (data && data.error) msg = data.error;
    else if (data && typeof data.detail === "string") msg = data.detail;
    else if (data && Array.isArray(data.detail) && data.detail[0]) msg = data.detail[0].msg;
    if (res.status === 401 && auth && onUnauthorized) {
      if (IS_TEST) inMemoryTestToken = "";
      onUnauthorized(path);
    }
    throw new ApiError(msg, res.status, data);
  }
  return data;
}

const qs = (params = {}) => {
  const p = Object.entries(params).filter(([, v]) => v !== "" && v != null);
  return p.length ? "?" + new URLSearchParams(p).toString() : "";
};

export const api = {
  health: () => request("/", { auth: false }),
  authStores: () => request("/auth/stores", { auth: false }),
  register: (body) => request("/auth/register", { method: "POST", body, auth: false }),
  verifyRegistration: (body) => request("/auth/register/verify", { method: "POST", body, auth: false }),
  resendRegistration: (body) => request("/auth/register/resend", { method: "POST", body, auth: false }),
  requestClaim: (body) => request("/auth/claim/request", { method: "POST", body, auth: false }),
  completeClaim: (body) => request("/auth/claim/complete", { method: "POST", body, auth: false }),
  login: async (body) => {
    const res = await request("/auth/login", { method: "POST", body, auth: false });
    if (IS_TEST && res && (res.access_token || res.token)) {
      inMemoryTestToken = res.access_token || res.token;
    }
    return res;
  },
  logout: async () => {
    try {
      return await request("/auth/logout", { method: "POST" });
    } finally {
      if (IS_TEST) inMemoryTestToken = "";
    }
  },
  logoutAll: (body = { keep_current: true }) => request("/auth/logout-all", { method: "POST", body }),
  me: () => request("/auth/me", { auth: false }),
  changePassword: async (body) => {
    const res = await request("/auth/change-password", { method: "POST", body });
    if (IS_TEST && res && (res.access_token || res.token)) {
      inMemoryTestToken = res.access_token || res.token;
    }
    return res;
  },
  forgotPassword: (body) => request("/auth/forgot-password", { method: "POST", body, auth: false }),
  forgotUsername: (body) => request("/auth/forgot-username", { method: "POST", body, auth: false }),
  verifyResetToken: (body) => request("/auth/verify-reset-token", { method: "POST", body, auth: false }),
  resetPassword: (body) => request("/auth/reset-password", { method: "POST", body, auth: false }),
  requestEmailChange: (body) => request("/auth/email/request-change", { method: "POST", body }),
  verifyEmail: (body) => request("/auth/email/verify", { method: "POST", body }),
  stores: () => request("/stores"),
  medicines: () => request("/medicines"),
  summary: () => request("/dashboard/summary"),
  salesTrend: (days = 60) => request("/dashboard/sales-trend" + qs({ days })),
  inventory: (params) => request("/inventory" + qs(params)),
  receiveStock: (body) => request("/inventory/receive", { method: "POST", body }),
  disposeStock: (body) => request("/inventory/dispose", { method: "POST", body }),
  disposals: (params) => request("/inventory/disposals" + qs(params)),
  sell: (body) => request("/billing/sale", { method: "POST", body }),
  recentSales: (params) => request("/billing/recent" + qs(params)),
  alerts: (params) => request("/alerts" + qs(params)),
  forecast: (storeId, medicineId) => request(`/forecast/${storeId}/${medicineId}`),
  evaluation: () => request("/forecast/evaluation"),
  retrain: () => request("/forecast/retrain", { method: "POST" }),
  reorder: (params) => request("/reorder" + qs(params)),
  anomalies: (days = 90) => request("/anomalies" + qs({ days })),
  meshRecommendations: () => request("/mesh/recommendations"),
  transfers: (params) => request("/mesh/transfers" + qs(params)),
  createTransfer: (body) => request("/mesh/transfers", { method: "POST", body }),
  approveTransfer: (id) => request(`/mesh/transfers/${id}/approve`, { method: "POST" }),
  rejectTransfer: (id) => request(`/mesh/transfers/${id}/reject`, { method: "POST" }),
};
