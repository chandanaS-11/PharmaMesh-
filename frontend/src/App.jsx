import React, { Suspense, lazy, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, setAuthToken, setUnauthorizedHandler } from "./api.js";
import { AppCtx, ErrorBox, Field, Loading, shortStore, useApi } from "./ui.jsx";
import Login from "./pages/Login.jsx";

const Dashboard = lazy(() => import("./pages/Dashboard.jsx"));
const Inventory = lazy(() => import("./pages/Inventory.jsx"));
const Billing = lazy(() => import("./pages/Billing.jsx"));
const Alerts = lazy(() => import("./pages/Alerts.jsx"));
const Forecast = lazy(() => import("./pages/Forecast.jsx"));
const Reorder = lazy(() => import("./pages/Reorder.jsx"));
const Anomalies = lazy(() => import("./pages/Anomalies.jsx"));
const Mesh = lazy(() => import("./pages/Mesh.jsx"));
const Settings = lazy(() => import("./pages/Settings.jsx"));

const PAGES = [
  { id: "dashboard", label: "Dashboard", icon: "\u25A6", C: Dashboard },
  { id: "inventory", label: "Inventory", icon: "\u25A4", C: Inventory },
  { id: "billing", label: "Billing (FEFO)", icon: "\u25CE", C: Billing },
  { id: "alerts", label: "Alerts", icon: "\u25B2", C: Alerts },
  { id: "forecast", label: "Forecast", icon: "\u2197", C: Forecast },
  { id: "reorder", label: "Reorder", icon: "\u21BB", C: Reorder },
  { id: "anomalies", label: "Anomalies", icon: "\u25C9", C: Anomalies },
  { id: "mesh", label: "Mesh Transfers", icon: "\u21C4", C: Mesh },
  { id: "settings", label: "Settings", icon: "\u2699", C: Settings },
];

const AUTH_HASHES = new Set(["login", "register", "forgot-password", "forgot-username", "reset-password", "claim"]);

function rawHashId() {
  return (window.location.hash || "").slice(1).split("?")[0];
}

function pageFromHash(fallback = "dashboard") {
  const id = rawHashId();
  return PAGES.some((p) => p.id === id) ? id : fallback;
}

function FirstLoginPasswordScreen({ session, onCompleted, onLogout }) {
  const [curPw, setCurPw] = useState("");
  const [newPw, setNewPw] = useState("");
  const [confirmPw, setConfirmPw] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e) {
    e.preventDefault();
    setError("");
    if (!curPw || !newPw) {
      setError("Enter your temporary password and choose a new password.");
      return;
    }
    if (newPw !== confirmPw) {
      setError("New password and confirmation do not match.");
      return;
    }
    setBusy(true);
    try {
      const res = await api.changePassword({ current_password: curPw, new_password: newPw });
      onCompleted({ expires_at: res.expires_at, must_change_password: false });
    } catch (err) {
      setError(err.message || "Could not update password.");
    }
    setBusy(false);
  }

  return (
    <div className="login-page">
      <section className="login-card first-login-card" aria-label="First login password change">
        <div className="brand" style={{ padding: 0, color: "var(--navy)" }}>Pharma<span>Mesh+</span></div>
        <h1 style={{ marginTop: 8 }}>Set New Store Password</h1>
        <p className="muted" style={{ marginTop: 4, marginBottom: 16 }}>
          Signed in as <strong>{session.username}</strong> at <strong>{session.store.name}</strong>.
          A password change is required on first login before accessing store operations.
        </p>

        <form onSubmit={submit} className="login-form" noValidate>
          <Field label="Current / temporary password">
            <input
              type="password"
              autoComplete="current-password"
              value={curPw}
              onChange={(e) => setCurPw(e.target.value)}
              placeholder="Enter temporary password"
            />
          </Field>
          <Field label="New password">
            <input
              type="password"
              autoComplete="new-password"
              value={newPw}
              onChange={(e) => setNewPw(e.target.value)}
              placeholder="Min 8 chars, upper, lower, number, symbol"
            />
          </Field>
          <Field label="Confirm new password">
            <input
              type="password"
              autoComplete="new-password"
              value={confirmPw}
              onChange={(e) => setConfirmPw(e.target.value)}
              placeholder="Re-enter new password"
            />
          </Field>
          {error && <div className="state error" role="alert">{error}</div>}
          <button type="submit" className="btn login-btn" disabled={busy}>
            {busy ? "Updating..." : "Save password & continue"}
          </button>
          <button type="button" className="btn secondary" onClick={onLogout}>
            Log out
          </button>
        </form>
      </section>
    </div>
  );
}

function AuthenticatedShell({ session, initialPage, updateSession, onLogout }) {
  const [page, setPage] = useState(() => pageFromHash(initialPage || "dashboard"));
  const [toasts, setToasts] = useState([]);
  const [version, setVersion] = useState(0);

  const boot = useApi(async () => {
    const [stores, medicines] = await Promise.all([api.stores(), api.medicines()]);
    return { stores, medicines };
  }, [session.store.id]);
  const health = useApi(() => api.health(), []);
  const alertsRes = useApi(() => api.alerts({}), [session.store.id, version]);

  const toast = useCallback((message, type = "info") => {
    const id = Math.random();
    setToasts((t) => [...t, { id, message, type }]);
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), 4500);
  }, []);
  const refresh = useCallback(() => setVersion((v) => v + 1), []);
  const navigate = useCallback((nextPage) => {
    if (PAGES.some((p) => p.id === nextPage)) setPage(nextPage);
  }, []);

  // Redirect authenticated users away from auth hashes (#login, #register, etc.) to dashboard
  useEffect(() => {
    const currentHash = rawHashId();
    if (!currentHash || AUTH_HASHES.has(currentHash)) {
      setPage("dashboard");
      window.location.hash = "dashboard";
    } else if (window.location.hash !== `#${page}`) {
      window.location.hash = page;
    }
  }, [page]);

  useEffect(() => {
    const onHash = () => {
      const h = rawHashId();
      if (!h || AUTH_HASHES.has(h)) {
        setPage("dashboard");
        window.location.hash = "dashboard";
      } else {
        setPage(pageFromHash("dashboard"));
      }
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  const ctx = useMemo(() => ({
    currentStore: session.store,
    username: session.username,
    account: session,
    updateSession,
    stores: boot.data?.stores || [],
    medicines: boot.data?.medicines || [],
    alertsData: alertsRes,
    toast,
    refresh,
    navigate,
    logout: onLogout,
    version,
  }), [session, updateSession, boot.data, alertsRes, toast, refresh, navigate, onLogout, version]);

  const Current = PAGES.find((p) => p.id === page).C;
  const critical = alertsRes.data ? alertsRes.data.alerts.filter((a) => a.severity === "critical").length : 0;

  return (
    <AppCtx.Provider value={ctx}>
      <div className="layout">
        <aside className="sidebar">
          <div className="brand">Pharma<span>Mesh+</span></div>
          <div className="tagline">Smart Inventory &amp; Pharmacy Intelligence</div>

          <button
            type="button"
            className="store-pill store-pill-btn"
            aria-label="Logged in store settings"
            onClick={() => navigate("settings")}
          >
            <div className="store-pill-name">{shortStore(session.store.name)}</div>
            <div className="store-pill-user">Signed in as <strong>{session.username}</strong></div>
          </button>

          <nav className="nav" aria-label="Primary navigation">
            {PAGES.map((p) => (
              <button
                type="button"
                key={p.id}
                className={page === p.id ? "active" : ""}
                aria-current={page === p.id ? "page" : undefined}
                onClick={() => setPage(p.id)}
              >
                <span aria-hidden="true">{p.icon}</span> {p.label}
                {p.id === "alerts" && critical > 0 && <span className="badge-count">{critical}</span>}
              </button>
            ))}
          </nav>

          <div className="sidebar-foot">
            <div className="status">
              <span className={"dot " + (health.data ? "ok" : "")} />
              {health.data ? "API connected" : health.loading ? "Connecting..." : "API offline"}
            </div>
            <button type="button" className="btn-logout" onClick={onLogout}>Log out</button>
          </div>
        </aside>

        <main className="main">
          {boot.loading && !boot.data ? <Loading text="Loading store workspace..." /> :
            boot.error ? <ErrorBox error={boot.error} onRetry={boot.reload} /> : (
              <Suspense fallback={<Loading text="Loading view..." />}>
                <Current key={`${session.store.id}-${page}`} />
              </Suspense>
            )}
        </main>
      </div>
      <div className="toast-stack" aria-live="polite">
        {toasts.map((t) => <div key={t.id} className={"toast " + t.type}>{t.message}</div>)}
      </div>
    </AppCtx.Provider>
  );
}

export default function App() {
  const [session, setSession] = useState(null);
  const [checking, setChecking] = useState(true);
  const [authNotice, setAuthNotice] = useState("");
  const [intendedPage, setIntendedPage] = useState(() => {
    const h = rawHashId();
    return PAGES.some((p) => p.id === h) ? h : "dashboard";
  });
  const sessionRef = useRef(null);
  sessionRef.current = session;

  const redirectToLogin = useCallback((notice = "") => {
    setSession(null);
    if (notice) setAuthNotice(notice);
    const h = rawHashId();
    if (!AUTH_HASHES.has(h)) {
      window.location.hash = "login";
    }
  }, []);

  const updateSession = useCallback((patch) => {
    setSession((prev) => (prev ? { ...prev, ...patch } : prev));
  }, []);

  const handleLogout = useCallback(async () => {
    try { await api.logout(); } catch { /* ignore network errors on logout */ }
    setAuthToken("");
    setIntendedPage("dashboard");
    setSession(null);
    setAuthNotice("You have been signed out.");
    window.location.hash = "login";
  }, []);

  useEffect(() => {
    setUnauthorizedHandler(() => {
      if (sessionRef.current) {
        redirectToLogin("Your session expired or was signed out. Please sign in again.");
      }
    });
    return () => setUnauthorizedHandler(null);
  }, [redirectToLogin]);

  // Verify existing HttpOnly cookie session on initial load / page refresh
  useEffect(() => {
    let active = true;
    api.me()
      .then((info) => {
        if (!active) return;
        setSession({
          store: info.store,
          username: info.username,
          email: info.email,
          email_verified: info.email_verified,
          pending_email: info.pending_email,
          must_change_password: info.must_change_password,
          expires_at: info.expires_at,
        });
        const h = rawHashId();
        if (!h || AUTH_HASHES.has(h)) {
          window.location.hash = "dashboard";
        }
      })
      .catch(() => {
        if (!active) return;
        setAuthToken("");
        const h = rawHashId();
        if (h && !AUTH_HASHES.has(h)) {
          if (PAGES.some((p) => p.id === h)) {
            setIntendedPage(h);
            setAuthNotice("Please sign in to continue.");
          }
          window.location.hash = "login";
        } else if (!h) {
          window.location.hash = "login";
        }
        setSession(null);
      })
      .finally(() => {
        if (active) setChecking(false);
      });
    return () => { active = false; };
  }, []);

  // Guard protected hashes while unauthenticated
  useEffect(() => {
    if (checking || session) return undefined;
    const onHash = () => {
      const h = rawHashId();
      if (h && !AUTH_HASHES.has(h)) {
        if (PAGES.some((p) => p.id === h)) {
          setIntendedPage(h);
          setAuthNotice("Please sign in to access that page.");
        }
        window.location.hash = "login";
      }
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, [checking, session]);

  if (checking) {
    return (
      <div className="login-page">
        <div className="login-checking"><Loading text="Verifying store session..." /></div>
      </div>
    );
  }
  if (!session) {
    return (
      <Login
        initialNotice={authNotice}
        onLogin={(s) => {
          setAuthNotice("");
          setSession(s);
          if (!s.must_change_password) {
            window.location.hash = intendedPage || "dashboard";
          }
        }}
      />
    );
  }
  if (session.must_change_password) {
    return (
      <FirstLoginPasswordScreen
        session={session}
        onCompleted={(patch) => {
          updateSession(patch);
          window.location.hash = intendedPage || "dashboard";
        }}
        onLogout={handleLogout}
      />
    );
  }
  return (
    <AuthenticatedShell
      session={session}
      initialPage={intendedPage}
      updateSession={updateSession}
      onLogout={handleLogout}
    />
  );
}
