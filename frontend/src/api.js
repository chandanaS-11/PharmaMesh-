// One place for every call to the PharmaMesh+ backend.
const BASE = (import.meta.env && import.meta.env.VITE_API_URL) || "http://127.0.0.1:8000";

export class ApiError extends Error {
  constructor(message, status, data) {
    super(message);
    this.status = status;
    this.data = data;
  }
}

async function request(path, { method = "GET", body } = {}) {
  let res;
  try {
    res = await fetch(BASE + path, {
      method,
      headers: { "Content-Type": "application/json" },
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
    throw new ApiError(msg, res.status, data);
  }
  return data;
}

const qs = (params = {}) => {
  const p = Object.entries(params).filter(([, v]) => v !== "" && v != null);
  return p.length ? "?" + new URLSearchParams(p).toString() : "";
};

export const api = {
  health: () => request("/"),
  stores: () => request("/stores"),
  medicines: () => request("/medicines"),
  summary: () => request("/dashboard/summary"),
  salesTrend: (days = 60) => request("/dashboard/sales-trend" + qs({ days })),
  inventory: (params) => request("/inventory" + qs(params)),
  receiveStock: (body) => request("/inventory/receive", { method: "POST", body }),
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
