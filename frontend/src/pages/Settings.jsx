import React, { useState } from "react";
import { api } from "../api.js";
import { Badge, Card, Field, Kpi, shortStore, useApp } from "../ui.jsx";

function initialVerifyToken() {
  try {
    return new URLSearchParams(window.location.search).get("verify_email_token") || "";
  } catch {
    return "";
  }
}

export default function Settings() {
  const { currentStore, account, updateSession, toast, logout } = useApp();

  // Change password state
  const [curPw, setCurPw] = useState("");
  const [newPw, setNewPw] = useState("");
  const [confirmPw, setConfirmPw] = useState("");
  const [pwBusy, setPwBusy] = useState(false);
  const [pwMsg, setPwMsg] = useState(null);

  // Email change + verification state
  const [newEmail, setNewEmail] = useState(account?.pending_email || account?.email || "");
  const [emailPw, setEmailPw] = useState("");
  const [verifyToken, setVerifyToken] = useState(initialVerifyToken);
  const [emailBusy, setEmailBusy] = useState(false);
  const [verifyBusy, setVerifyBusy] = useState(false);
  const [emailMsg, setEmailMsg] = useState(null);

  // Reset email & session state
  const [resetBusy, setResetBusy] = useState(false);
  const [sessionBusy, setSessionBusy] = useState(false);

  async function submitPasswordChange(e) {
    e.preventDefault();
    setPwMsg(null);
    if (!curPw || !newPw) {
      setPwMsg({ tone: "error", text: "Enter your current password and a new password." });
      return;
    }
    if (newPw !== confirmPw) {
      setPwMsg({ tone: "error", text: "New password and confirmation do not match." });
      return;
    }
    setPwBusy(true);
    try {
      const res = await api.changePassword({ current_password: curPw, new_password: newPw });
      updateSession({ expires_at: res.expires_at, must_change_password: false });
      setCurPw("");
      setNewPw("");
      setConfirmPw("");
      setPwMsg({ tone: "success", text: "Password updated. All previous sessions have been invalidated." });
      toast("Password changed successfully.", "success");
    } catch (err) {
      setPwMsg({ tone: "error", text: err.message });
    }
    setPwBusy(false);
  }

  async function submitEmailRequest(e) {
    e.preventDefault();
    setEmailMsg(null);
    if (!newEmail.trim() || !emailPw) {
      setEmailMsg({ tone: "error", text: "Enter the email address and your current password." });
      return;
    }
    setEmailBusy(true);
    try {
      const res = await api.requestEmailChange({
        new_email: newEmail.trim(),
        current_password: emailPw,
      });
      setEmailPw("");
      updateSession({ pending_email: res.pending_email });
      setEmailMsg({ tone: "success", text: res.message });
      toast("Verification email sent.", "success");
    } catch (err) {
      setEmailMsg({ tone: "error", text: err.message });
    }
    setEmailBusy(false);
  }

  async function submitEmailVerify(e) {
    e.preventDefault();
    setEmailMsg(null);
    if (!verifyToken.trim()) {
      setEmailMsg({ tone: "error", text: "Enter the verification token sent to your email." });
      return;
    }
    setVerifyBusy(true);
    try {
      const res = await api.verifyEmail({ token: verifyToken.trim() });
      updateSession({
        email: res.email,
        email_verified: res.email_verified,
        pending_email: res.pending_email,
      });
      setVerifyToken("");
      if (window.location.search.includes("verify_email_token=")) {
        window.history.replaceState({}, "", window.location.pathname + window.location.hash);
      }
      setEmailMsg({ tone: "success", text: `Email ${res.email} verified and saved.` });
      toast("Registered email verified.", "success");
    } catch (err) {
      setEmailMsg({ tone: "error", text: err.message });
    }
    setVerifyBusy(false);
  }

  async function triggerResetEmail() {
    setResetBusy(true);
    try {
      const res = await api.forgotPassword({
        identifier: account?.email || account?.username,
        store_id: currentStore?.id,
      });
      toast(res.message, "success");
    } catch (err) {
      toast(err.message, "error");
    }
    setResetBusy(false);
  }

  async function revokeOtherSessions() {
    setSessionBusy(true);
    try {
      const res = await api.logoutAll({ keep_current: true });
      toast(`Signed out ${res.revoked_sessions} other active session(s).`, "success");
    } catch (err) {
      toast(err.message, "error");
    }
    setSessionBusy(false);
  }

  async function revokeEverywhere() {
    setSessionBusy(true);
    try {
      await api.logoutAll({ keep_current: false });
    } catch {
      /* ignore */
    }
    await logout();
  }

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Store Settings</h1>
          <p>Manage store profile, registered email verification, password security, and active sessions for <strong>{shortStore(currentStore?.name)}</strong>.</p>
        </div>
      </div>

      <div className="grid kpis">
        <Kpi label="Store ID" value={`#${currentStore?.id ?? "-"}`} hint={currentStore?.name} />
        <Kpi label="Username" value={account?.username || "-"} hint="store login account" />
        <Kpi
          label="Registered email"
          value={account?.email || "-"}
          tone={account?.email_verified ? "green" : "orange"}
          hint={account?.email_verified ? "Verified" : "Unverified"}
        />
        <Kpi
          label="Session expires"
          value={account?.expires_at ? account.expires_at.replace("T", " ").slice(0, 16) : "-"}
          hint="active bearer session"
        />
      </div>

      <div className="grid two">
        <Card title="Store profile">
          <div className="modal-summary" style={{ marginBottom: 12 }}>
            <div><strong>Store name:</strong> {currentStore?.name}</div>
            <div><strong>Location:</strong> {currentStore?.latitude}, {currentStore?.longitude}</div>
            <div><strong>Username:</strong> {account?.username}</div>
            <div>
              <strong>Email:</strong> {account?.email}{" "}
              <Badge tone={account?.email_verified ? "green" : "orange"}>
                {account?.email_verified ? "Verified" : "Unverified"}
              </Badge>
            </div>
            {account?.pending_email && (
              <div><strong>Pending email verification:</strong> {account.pending_email}</div>
            )}
          </div>
          <p className="note" style={{ marginTop: 0 }}>
            {account?.email_verified
              ? "Each store uses its own unique verified email for self-service password recovery."
              : "Verify your store's unique email address in 'Update & verify email' to enable self-service password recovery."}
          </p>
          <button
            type="button"
            className="btn secondary"
            disabled={resetBusy || !account?.email_verified}
            onClick={triggerResetEmail}
          >
            {resetBusy ? "Sending..." : "Send password reset email"}
          </button>
        </Card>

        <Card title="Change password">
          <form onSubmit={submitPasswordChange} className="login-form">
            <Field label="Current password">
              <input
                type="password"
                autoComplete="current-password"
                value={curPw}
                onChange={(e) => setCurPw(e.target.value)}
                placeholder="Enter current password"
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
            {pwMsg && (
              <div className={`state ${pwMsg.tone === "error" ? "error" : "success-box"}`} role="alert">
                {pwMsg.text}
              </div>
            )}
            <button type="submit" className="btn" disabled={pwBusy}>
              {pwBusy ? "Updating..." : "Update password"}
            </button>
          </form>
        </Card>

        <Card title="Update & verify email">
          <form onSubmit={submitEmailRequest} className="login-form" style={{ marginBottom: 16 }}>
            <Field label="Email address to register / verify">
              <input
                type="email"
                value={newEmail}
                onChange={(e) => setNewEmail(e.target.value)}
                placeholder="store1@example.com"
              />
            </Field>
            <Field label="Confirm current password">
              <input
                type="password"
                autoComplete="current-password"
                value={emailPw}
                onChange={(e) => setEmailPw(e.target.value)}
                placeholder="Required to change registered email"
              />
            </Field>
            <button type="submit" className="btn secondary" disabled={emailBusy}>
              {emailBusy ? "Sending..." : "Send verification email"}
            </button>
          </form>

          <form onSubmit={submitEmailVerify} className="login-form">
            <Field label="Verification token">
              <input
                type="text"
                value={verifyToken}
                onChange={(e) => setVerifyToken(e.target.value)}
                placeholder="Paste verification token"
              />
            </Field>
            {emailMsg && (
              <div className={`state ${emailMsg.tone === "error" ? "error" : "success-box"}`} role="alert">
                {emailMsg.text}
              </div>
            )}
            <button type="submit" className="btn" disabled={verifyBusy}>
              {verifyBusy ? "Verifying..." : "Verify email address"}
            </button>
          </form>
          <div className="note">
            Without SMTP configured in local development, verification tokens are written to <code>backend/data/dev_outbox.json</code>.
          </div>
        </Card>

        <Card title="Session & security controls">
          <p className="muted" style={{ marginTop: 0 }}>
            Control active login sessions for {shortStore(currentStore?.name)}. Changing or resetting your password automatically revokes all existing sessions.
          </p>
          <div className="filters">
            <button type="button" className="btn secondary" disabled={sessionBusy} onClick={revokeOtherSessions}>
              Sign out other sessions
            </button>
            <button type="button" className="btn danger" disabled={sessionBusy} onClick={revokeEverywhere}>
              Sign out everywhere
            </button>
            <button type="button" className="btn" onClick={logout}>
              Log out
            </button>
          </div>
        </Card>
      </div>
    </>
  );
}
