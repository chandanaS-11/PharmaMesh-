import React, { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "./api.js";
import { AppCtx, ErrorBox, Loading, useApi } from "./ui.jsx";
import Dashboard from "./pages/Dashboard.jsx";
import Inventory from "./pages/Inventory.jsx";
import Billing from "./pages/Billing.jsx";
import Alerts from "./pages/Alerts.jsx";
import Forecast from "./pages/Forecast.jsx";
import Reorder from "./pages/Reorder.jsx";
import Anomalies from "./pages/Anomalies.jsx";
import Mesh from "./pages/Mesh.jsx";

const PAGES = [
  { id: "dashboard", label: "Dashboard", icon: "\u25A6", C: Dashboard },
  { id: "inventory", label: "Inventory", icon: "\u25A4", C: Inventory },
  { id: "billing", label: "Billing (FEFO)", icon: "\u25CE", C: Billing },
  { id: "alerts", label: "Alerts", icon: "\u25B2", C: Alerts },
  { id: "forecast", label: "Forecast", icon: "\u2197", C: Forecast },
  { id: "reorder", label: "Reorder", icon: "\u21BB", C: Reorder },
  { id: "anomalies", label: "Anomalies", icon: "\u25C9", C: Anomalies },
  { id: "mesh", label: "Mesh Transfers", icon: "\u21C4", C: Mesh },
];

export default function App() {
  const initial = (window.location.hash || "#dashboard").slice(1);
  const [page, setPage] = useState(PAGES.some((p) => p.id === initial) ? initial : "dashboard");
  const [toasts, setToasts] = useState([]);
  const [version, setVersion] = useState(0); // bump to make every page reload after data-changing actions

  const boot = useApi(async () => {
    const [stores, medicines] = await Promise.all([api.stores(), api.medicines()]);
    return { stores, medicines };
  }, []);
  const health = useApi(() => api.health(), []);
  const alertCount = useApi(() => api.alerts({}), [version]);

  const toast = useCallback((message, type = "info") => {
    const id = Math.random();
    setToasts((t) => [...t, { id, message, type }]);
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), 4500);
  }, []);
  const refresh = useCallback(() => setVersion((v) => v + 1), []);

  useEffect(() => { window.location.hash = page; }, [page]);

  const ctx = useMemo(() => ({ stores: boot.data?.stores || [], medicines: boot.data?.medicines || [], toast, refresh, version }),
    [boot.data, toast, refresh, version]);
  const Current = PAGES.find((p) => p.id === page).C;
  const critical = alertCount.data ? alertCount.data.alerts.filter((a) => a.severity === "critical").length : 0;

  return (
    <AppCtx.Provider value={ctx}>
      <div className="layout">
        <aside className="sidebar">
          <div className="brand">Pharma<span>Mesh+</span></div>
          <div className="tagline">Smart Inventory and Pharmacy Intelligence</div>
          <nav className="nav">
            {PAGES.map((p) => (
              <button key={p.id} className={page === p.id ? "active" : ""} onClick={() => setPage(p.id)}>
                <span>{p.icon}</span> {p.label}
                {p.id === "alerts" && critical > 0 && <span className="badge-count">{critical}</span>}
              </button>
            ))}
          </nav>
          <div className="status"><span className={"dot " + (health.data ? "ok" : "")} />{health.data ? "API connected" : health.loading ? "Connecting..." : "API offline"}</div>
        </aside>
        <main className="main">
          {boot.loading && !boot.data ? <Loading text="Connecting to the backend..." /> :
           boot.error ? <ErrorBox error={boot.error} onRetry={boot.reload} /> : <Current key={page} />}
        </main>
      </div>
      <div className="toast-stack" aria-live="polite">
        {toasts.map((t) => <div key={t.id} className={"toast " + t.type}>{t.message}</div>)}
      </div>
    </AppCtx.Provider>
  );
}
