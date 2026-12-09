import React, { useEffect, useState } from "react";
import { api } from "../api.js";
import { ErrorBox, Field, Loading } from "../ui.jsx";
import Register from "./Register.jsx";

function initialQueryParam(name) {
  try {
    return new URLSearchParams(window.location.search).get(name) || "";
  } catch {
    return "";
  }
}

export default function Login({ onLogin, initialNotice = "" }) {
  const urlResetToken = initialQueryParam("reset_token");
  const urlVerifyRegToken = initialQueryParam("verify_registration_token");
  const urlClaimToken = initialQueryParam("claim_token");
  const hashId = (window.location.hash || "").slice(1).split("?")[0];
  const hashMode = hashId === "register" ? "register"
    : hashId === "forgot-password" ? "forgot"
    : hashId === "forgot-username" ? "forgot-username"
    : hashId === "reset-password" ? "reset"
    : hashId === "claim" ? "register"
    : "signin";
  const initialMode = urlResetToken ? "reset" : (urlVerifyRegToken || urlClaimToken) ? "register" : hashMode;
  const [mode, setMode] = useState(initialMode); // 'signin' | 'register' | 'forgot' | 'forgot-username' | 'reset'
  const [stores, setStores] = useState([]);
  const [loadingStores, setLoadingStores] = useState(true);
  const [storesErr, setStoresErr] = useState(null);

  const [storeId, setStoreId] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [showPw, setShowPw] = useState(false);

  const [identifier, setIdentifier] = useState("");
  const [forgotStoreId, setForgotStoreId] = useState("");
  const [forgotEmail, setForgotEmail] = useState("");
  const [resetToken, setResetToken] = useState(urlResetToken);
  const [verifiedInfo, setVerifiedInfo] = useState(null);
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");

  const [error, setError] = useState("");
  const [notice, setNotice] = useState(initialNotice);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (initialNotice) setNotice(initialNotice);
  }, [initialNotice]);

  async function loadStores() {
    setLoadingStores(true);
    setStoresErr(null);
    try {
      const list = await api.authStores();
      setStores(list);
      if (list.length && !storeId) setStoreId(String(list[0].id));
    } catch (err) {
      setStoresErr(err);
    }
    setLoadingStores(false);
  }

  useEffect(() => {
    loadStores();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function switchMode(next) {
    setMode(next);
    setError("");
    setNotice("");
    if (next !== "reset") setVerifiedInfo(null);
    const nextHash = next === "register" ? "register"
      : next === "forgot" ? "forgot-password"
      : next === "forgot-username" ? "forgot-username"
      : next === "reset" ? "reset-password"
      : "login";
    if (window.location.hash !== `#${nextHash}`) {
      window.location.hash = nextHash;
    }
  }

  async function submitSignIn(e) {
    e.preventDefault();
    setError("");
    setNotice("");
    if (!storeId) {
      setError("Please select your pharmacy store.");
      return;
    }
    if (!username.trim() || !password) {
      setError("Please enter both username and password.");
      return;
    }
    setBusy(true);
    try {
      const res = await api.login({
        store_id: Number(storeId),
        username: username.trim(),
        password,
      });
      onLogin({
        store: res.store,
        username: res.username,
        email: res.email,
        email_verified: res.email_verified,
        pending_email: res.pending_email,
        must_change_password: res.must_change_password,
        expires_at: res.expires_at,
      });
    } catch (err) {
      setError(err.message || "Sign in failed.");
    }
    setBusy(false);
  }

  async function submitForgot(e) {
    e.preventDefault();
    setError("");
    setNotice("");
    if (!identifier.trim()) {
      setError("Enter your store username or registered email address.");
      return;
    }
    setBusy(true);
    try {
      const res = await api.forgotPassword({
        identifier: identifier.trim(),
        store_id: forgotStoreId ? Number(forgotStoreId) : null,
      });
      setNotice(res.message);
    } catch (err) {
      setError(err.message || "Could not request password reset.");
    }
    setBusy(false);
  }

  async function submitForgotUsername(e) {
    e.preventDefault();
    setError("");
    setNotice("");
    const cleanEmail = forgotEmail.trim();
    if (!cleanEmail || !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(cleanEmail)) {
      setError("Enter your verified registered store email address.");
      return;
    }
    setBusy(true);
    try {
      const res = await api.forgotUsername({
        email: cleanEmail,
        store_id: forgotStoreId ? Number(forgotStoreId) : null,
      });
      setNotice(res.message);
    } catch (err) {
      setError(err.message || "Could not request username reminder.");
    }
    setBusy(false);
  }

  async function verifyResetCode() {
    setError("");
    setNotice("");
    if (!resetToken.trim()) {
      setError("Enter the verification token sent to your store's registered email.");
      return;
    }
    setBusy(true);
    try {
      const info = await api.verifyResetToken({ token: resetToken.trim() });
      setVerifiedInfo(info);
      setNotice(`Email verified for ${info.store_name} (${info.email_hint}). Enter your new password below.`);
    } catch (err) {
      setVerifiedInfo(null);
      setError(err.message || "Verification token is invalid or has expired.");
    }
    setBusy(false);
  }

  async function submitReset(e) {
    e.preventDefault();
    setError("");
    setNotice("");
    if (!resetToken.trim()) {
      setError("Enter the password reset token from your email.");
      return;
    }
    if (newPassword !== confirmPassword) {
      setError("New password and confirmation do not match.");
      return;
    }
    setBusy(true);
    try {
      const res = await api.resetPassword({
        token: resetToken.trim(),
        new_password: newPassword,
      });
      setResetToken("");
      setNewPassword("");
      setConfirmPassword("");
      if (window.location.search.includes("reset_token=")) {
        window.history.replaceState({}, "", window.location.pathname + window.location.hash);
      }
      setMode("signin");
      setNotice(res.message || "Password reset complete. Sign in with your new password.");
    } catch (err) {
      setError(err.message || "Could not reset password.");
    }
    setBusy(false);
  }

  return (
    <div className="login-page">
      <div className="login-shell">
        <section className="login-hero" aria-label="PharmaMesh+ overview">
          <div className="brand login-brand">Pharma<span>Mesh+</span></div>
          <p className="login-subtitle">Smart Inventory &amp; Pharmacy Intelligence</p>
          <ul className="login-features">
            <li><strong>Batch &amp; FEFO Control</strong> — Sell earliest-expiry batches first and track shelf life in real time.</li>
            <li><strong>Demand &amp; Expiry Intelligence</strong> — Forecast daily demand, flag anomalies, and prevent stock-outs.</li>
            <li><strong>Inter-Store Stock Mesh</strong> — Move expiring surplus safely to partner stores that need it.</li>
          </ul>
          <div className="login-foot-note">
            Store accounts are initialized automatically on first startup. First-time temporary logins require setting a new password immediately.
          </div>
        </section>

        <section className="login-card" aria-label="Store authentication">
          {mode === "signin" && (
            <>
              <h1>Store Sign In</h1>
              <p className="muted" style={{ marginTop: 4, marginBottom: 18 }}>
                Sign in to access your pharmacy store&apos;s inventory, billing, forecasts, and transfers.
              </p>

              {loadingStores ? <Loading text="Loading stores..." /> : storesErr ? (
                <ErrorBox error={storesErr} onRetry={loadStores} />
              ) : (
                <form onSubmit={submitSignIn} className="login-form" noValidate>
                  <Field label="Pharmacy store">
                    <select
                      aria-label="Pharmacy store"
                      value={storeId}
                      onChange={(e) => { setStoreId(e.target.value); setError(""); }}
                    >
                      {stores.map((s) => (
                        <option key={s.id} value={s.id}>{s.name}</option>
                      ))}
                    </select>
                  </Field>

                  <Field label="Username">
                    <input
                      type="text"
                      autoComplete="username"
                      value={username}
                      onChange={(e) => { setUsername(e.target.value); setError(""); }}
                      placeholder="Enter store username"
                    />
                  </Field>

                  <Field label="Password">
                    <div className="pw-wrap">
                      <input
                        type={showPw ? "text" : "password"}
                        autoComplete="current-password"
                        value={password}
                        onChange={(e) => { setPassword(e.target.value); setError(""); }}
                        placeholder="Enter password"
                      />
                      <button
                        type="button"
                        className="pw-toggle"
                        onClick={() => setShowPw((v) => !v)}
                        aria-label={showPw ? "Hide password" : "Show password"}
                      >
                        {showPw ? "Hide" : "Show"}
                      </button>
                    </div>
                  </Field>

                  {notice && <div className="state success-box" role="status">{notice}</div>}
                  {error && <div className="state error" role="alert">{error}</div>}

                  <button className="btn login-btn" type="submit" disabled={busy || !stores.length}>
                    {busy ? "Signing in..." : "Sign in to store"}
                  </button>

                  <div className="login-links">
                    <button type="button" className="link-btn" onClick={() => switchMode("register")}>
                      Register Store
                    </button>
                    <button type="button" className="link-btn" onClick={() => switchMode("forgot-username")}>
                      Forgot Username?
                    </button>
                    <button type="button" className="link-btn" onClick={() => switchMode("forgot")}>
                      Forgot password?
                    </button>
                    <button type="button" className="link-btn" onClick={() => switchMode("reset")}>
                      Have a reset token?
                    </button>
                  </div>
                </form>
              )}
            </>
          )}

          {mode === "register" && (
            <Register
              stores={stores}
              initialVerifyToken={urlVerifyRegToken}
              initialClaimToken={urlClaimToken}
              onBackToSignIn={() => switchMode("signin")}
              onActivated={(res) => {
                if (res.store_id) setStoreId(String(res.store_id));
                if (res.username) setUsername(res.username);
                switchMode("signin");
                setNotice(res.message || "Store account activated. Sign in with your credentials.");
              }}
            />
          )}

          {mode === "forgot" && (
            <>
              <h1>Forgot Password</h1>
              <p className="muted" style={{ marginTop: 4, marginBottom: 18 }}>
                Enter your store&apos;s unique verified email (or username) to receive a single-use password recovery verification token.
              </p>

              <form onSubmit={submitForgot} className="login-form" noValidate>
                {stores.length > 0 && (
                  <Field label="Pharmacy store (optional)">
                    <select
                      aria-label="Recovery store filter"
                      value={forgotStoreId}
                      onChange={(e) => setForgotStoreId(e.target.value)}
                    >
                      <option value="">Match by unique registered email</option>
                      {stores.map((s) => (
                        <option key={s.id} value={s.id}>{s.name}</option>
                      ))}
                    </select>
                  </Field>
                )}

                <Field label="Username or verified store email">
                  <input
                    type="text"
                    value={identifier}
                    onChange={(e) => { setIdentifier(e.target.value); setError(""); }}
                    placeholder="e.g. north@pharmacy.com or store2"
                  />
                </Field>

                {notice && <div className="state success-box" role="status">{notice}</div>}
                {error && <div className="state error" role="alert">{error}</div>}

                <button className="btn login-btn" type="submit" disabled={busy}>
                  {busy ? "Sending..." : "Send reset instructions"}
                </button>

                <div className="note" style={{ marginTop: 0 }}>
                  In local development without SMTP configured, reset emails are written to <code>backend/data/dev_outbox.json</code>.
                </div>

                  <div className="login-links">
                    <button type="button" className="link-btn" onClick={() => switchMode("signin")}>
                      Back to sign in
                    </button>
                    <button type="button" className="link-btn" onClick={() => switchMode("reset")}>
                      Enter reset token
                    </button>
                  </div>
                </form>
              </>
            )}

          {mode === "forgot-username" && (
            <>
              <h1>Forgot Username</h1>
              <p className="muted" style={{ marginTop: 4, marginBottom: 18 }}>
                Enter your store&apos;s verified registered email address to receive your username recovery reminder.
              </p>

              <form onSubmit={submitForgotUsername} className="login-form" noValidate>
                {stores.length > 0 && (
                  <Field label="Pharmacy store (optional)">
                    <select
                      aria-label="Username recovery store filter"
                      value={forgotStoreId}
                      onChange={(e) => setForgotStoreId(e.target.value)}
                    >
                      <option value="">Match by unique verified email</option>
                      {stores.map((s) => (
                        <option key={s.id} value={s.id}>{s.name}</option>
                      ))}
                    </select>
                  </Field>
                )}

                <Field label="Verified registered email">
                  <input
                    type="email"
                    autoComplete="email"
                    value={forgotEmail}
                    onChange={(e) => { setForgotEmail(e.target.value); setError(""); }}
                    placeholder="e.g. central@pharmacy.com"
                  />
                </Field>

                {notice && <div className="state success-box" role="status">{notice}</div>}
                {error && <div className="state error" role="alert">{error}</div>}

                <button className="btn login-btn" type="submit" disabled={busy}>
                  {busy ? "Sending..." : "Send username reminder"}
                </button>

                <div className="note" style={{ marginTop: 0 }}>
                  In local development without SMTP configured, username recovery messages are written to <code>backend/data/dev_outbox.json</code>.
                </div>

                <div className="login-links">
                  <button type="button" className="link-btn" onClick={() => switchMode("signin")}>
                    Back to sign in
                  </button>
                  <button type="button" className="link-btn" onClick={() => switchMode("forgot")}>
                    Forgot password?
                  </button>
                </div>
              </form>
            </>
          )}

          {mode === "reset" && (
            <>
              <h1>Reset Password</h1>
              <p className="muted" style={{ marginTop: 4, marginBottom: 18 }}>
                Verify the single-use token sent to your store&apos;s unique registered email, then set a strong new password.
              </p>

              <form onSubmit={submitReset} className="login-form" noValidate>
                <Field label="Reset verification token">
                  <div className="pw-wrap">
                    <input
                      type="text"
                      value={resetToken}
                      onChange={(e) => { setResetToken(e.target.value); setVerifiedInfo(null); setError(""); }}
                      placeholder="Paste verification token"
                    />
                    <button
                      type="button"
                      className="pw-toggle"
                      disabled={busy || !resetToken.trim()}
                      onClick={verifyResetCode}
                    >
                      Verify token
                    </button>
                  </div>
                </Field>

                {verifiedInfo && (
                  <div className="state success-box" role="status">
                    Verified for <strong>{verifiedInfo.store_name}</strong> ({verifiedInfo.email_hint}).
                  </div>
                )}

                <Field label="New password">
                  <input
                    type="password"
                    autoComplete="new-password"
                    value={newPassword}
                    onChange={(e) => { setNewPassword(e.target.value); setError(""); }}
                    placeholder="Min 8 chars, upper, lower, number, symbol"
                  />
                </Field>

                <Field label="Confirm new password">
                  <input
                    type="password"
                    autoComplete="new-password"
                    value={confirmPassword}
                    onChange={(e) => { setConfirmPassword(e.target.value); setError(""); }}
                    placeholder="Re-enter new password"
                  />
                </Field>

                {notice && !verifiedInfo && <div className="state success-box" role="status">{notice}</div>}
                {error && <div className="state error" role="alert">{error}</div>}

                <button className="btn login-btn" type="submit" disabled={busy}>
                  {busy ? "Resetting..." : "Reset password"}
                </button>

                <div className="login-links">
                  <button type="button" className="link-btn" onClick={() => switchMode("signin")}>
                    Back to sign in
                  </button>
                  <button type="button" className="link-btn" onClick={() => switchMode("forgot")}>
                    Request new token
                  </button>
                </div>
              </form>
            </>
          )}
        </section>
      </div>
    </div>
  );
}
