import React, { useEffect, useState } from "react";
import { api } from "../api.js";
import { ErrorBox, Field, Loading } from "../ui.jsx";

function validatePasswordClient(pw) {
  const missing = [];
  if (pw.length < 8) missing.push("at least 8 characters");
  if (!/[A-Z]/.test(pw)) missing.push("an uppercase letter");
  if (!/[a-z]/.test(pw)) missing.push("a lowercase letter");
  if (!/[0-9]/.test(pw)) missing.push("a number");
  if (!/[^A-Za-z0-9]/.test(pw)) missing.push("a special character");
  return missing.length ? `Password must include ${missing.join(", ")}.` : "";
}

export default function Register({
  stores: initialStores,
  initialVerifyToken = "",
  initialClaimToken = "",
  onBackToSignIn,
  onActivated,
}) {
  const [stores, setStores] = useState(initialStores || []);
  const [loadingStores, setLoadingStores] = useState(!(initialStores && initialStores.length));
  const [storesErr, setStoresErr] = useState(null);

  const initialStep = initialClaimToken ? "claim_complete" : initialVerifyToken ? "verify" : "form";
  const [step, setStep] = useState(initialStep); // 'form' | 'verify' | 'claim_request' | 'claim_complete'
  const [storeId, setStoreId] = useState(initialStores?.[0] ? String(initialStores[0].id) : "");
  const [username, setUsername] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [showPw, setShowPw] = useState(false);

  const [verifyToken, setVerifyToken] = useState(initialVerifyToken);
  const [claimToken, setClaimToken] = useState(initialClaimToken);
  const [claimUsername, setClaimUsername] = useState("");
  const [claimPassword, setClaimPassword] = useState("");
  const [claimConfirmPassword, setClaimConfirmPassword] = useState("");
  const [registeredInfo, setRegisteredInfo] = useState(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);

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
    if (initialStores && initialStores.length) {
      setStores(initialStores);
      if (!storeId) setStoreId(String(initialStores[0].id));
      setLoadingStores(false);
    } else {
      loadStores();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialStores]);

  async function submitRegister(e) {
    e.preventDefault();
    setError("");
    setNotice("");
    if (!storeId) {
      setError("Please select one of the four predefined pharmacy stores.");
      return;
    }
    if (!username.trim()) {
      setError("Please enter a username.");
      return;
    }
    if (!email.trim() || !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email.trim())) {
      setError("Please enter a valid email address.");
      return;
    }
    const pwErr = validatePasswordClient(password);
    if (pwErr) {
      setError(pwErr);
      return;
    }
    if (password !== confirmPassword) {
      setError("Password and confirm password do not match.");
      return;
    }

    setBusy(true);
    try {
      const res = await api.register({
        store_id: Number(storeId),
        username: username.trim(),
        email: email.trim(),
        password,
      });
      setRegisteredInfo(res);
      setPassword("");
      setConfirmPassword("");
      setStep("verify");
      setNotice(res.message);
    } catch (err) {
      setError(err.message || "Store registration failed.");
    }
    setBusy(false);
  }

  async function submitVerify(e) {
    e.preventDefault();
    setError("");
    setNotice("");
    if (!verifyToken.trim()) {
      setError("Enter the verification token sent to your store's registered email.");
      return;
    }
    setBusy(true);
    try {
      const res = await api.verifyRegistration({ token: verifyToken.trim() });
      setVerifyToken("");
      if (window.location.search.includes("verify_registration_token=")) {
        window.history.replaceState({}, "", window.location.pathname + window.location.hash);
      }
      if (onActivated) {
        onActivated(res);
      } else {
        setNotice(res.message || "Store account activated. You can now sign in.");
      }
    } catch (err) {
      setError(err.message || "Email verification failed.");
    }
    setBusy(false);
  }

  async function resendEmail() {
    const ident = registeredInfo?.email || email.trim() || username.trim();
    if (!ident) {
      setError("Enter your username or registered email first to resend verification.");
      return;
    }
    setError("");
    setNotice("");
    setBusy(true);
    try {
      const res = await api.resendRegistration({
        identifier: ident,
        store_id: storeId ? Number(storeId) : null,
      });
      setNotice(res.message);
    } catch (err) {
      setError(err.message || "Could not resend verification email.");
    }
    setBusy(false);
  }

  async function submitClaimRequest(e) {
    e.preventDefault();
    setError("");
    setNotice("");
    if (!storeId) {
      setError("Please select your pharmacy store.");
      return;
    }
    if (!email.trim() || !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email.trim())) {
      setError("Please enter your store's registered email address.");
      return;
    }
    setBusy(true);
    try {
      const res = await api.requestClaim({ store_id: Number(storeId), email: email.trim() });
      setNotice(res.message);
      setStep("claim_complete");
    } catch (err) {
      setError(err.message || "Could not start store onboarding claim.");
    }
    setBusy(false);
  }

  async function submitClaimComplete(e) {
    e.preventDefault();
    setError("");
    setNotice("");
    if (!claimToken.trim()) {
      setError("Enter the verification token sent to your store's registered email.");
      return;
    }
    if (!claimUsername.trim()) {
      setError("Choose a username for your store.");
      return;
    }
    const pwErr = validatePasswordClient(claimPassword);
    if (pwErr) {
      setError(pwErr);
      return;
    }
    if (claimPassword !== claimConfirmPassword) {
      setError("Password and confirm password do not match.");
      return;
    }
    setBusy(true);
    try {
      const res = await api.completeClaim({
        token: claimToken.trim(),
        username: claimUsername.trim(),
        new_password: claimPassword,
      });
      setClaimToken("");
      setClaimPassword("");
      setClaimConfirmPassword("");
      if (window.location.search.includes("claim_token=")) {
        window.history.replaceState({}, "", window.location.pathname + window.location.hash);
      }
      if (onActivated) {
        onActivated(res);
      } else {
        setNotice(res.message || "Store onboarding complete.");
      }
    } catch (err) {
      setError(err.message || "Could not complete store onboarding.");
    }
    setBusy(false);
  }

  if (step === "claim_request") {
    return (
      <>
        <h1>Claim Preinitialized Store</h1>
        <p className="muted" style={{ marginTop: 4, marginBottom: 18 }}>
          Verify ownership of your store&apos;s pre-registered email to set your own username and permanent password.
        </p>

        <form onSubmit={submitClaimRequest} className="login-form" noValidate>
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

          <Field label="Registered store email">
            <input
              type="email"
              value={email}
              onChange={(e) => { setEmail(e.target.value); setError(""); }}
              placeholder="Enter registered email for this store"
            />
          </Field>

          {notice && <div className="state success-box" role="status">{notice}</div>}
          {error && <div className="state error" role="alert">{error}</div>}

          <button className="btn login-btn" type="submit" disabled={busy || !stores.length}>
            {busy ? "Sending..." : "Send claim verification email"}
          </button>

          <div className="note" style={{ marginTop: 0 }}>
            If SMTP is unavailable in local development, generate a single-use claim token directly in your backend terminal with{" "}
            <code>python -m scripts.manage_accounts onboard --store-id &lt;id&gt; --email &lt;owner-email&gt;</code>, then click{" "}
            <strong>Have a claim token?</strong> below.
          </div>

          <div className="login-links">
            <button type="button" className="link-btn" onClick={() => { setStep("claim_complete"); setError(""); setNotice(""); }}>
              Have a claim token?
            </button>
            <button type="button" className="link-btn" onClick={() => { setStep("form"); setError(""); setNotice(""); }}>
              Back to Register
            </button>
            <button type="button" className="link-btn" onClick={onBackToSignIn}>
              Back to Sign In
            </button>
          </div>
        </form>
      </>
    );
  }

  if (step === "claim_complete") {
    return (
      <>
        <h1>Complete Store Onboarding</h1>
        <p className="muted" style={{ marginTop: 4, marginBottom: 18 }}>
          Enter the single-use verification token sent to your store&apos;s registered email and choose your username and password.
        </p>

        <form onSubmit={submitClaimComplete} className="login-form" noValidate>
          <Field label="Claim verification token">
            <input
              type="text"
              value={claimToken}
              onChange={(e) => { setClaimToken(e.target.value); setError(""); }}
              placeholder="Paste verification token"
            />
          </Field>

          <Field label="Store username">
            <input
              type="text"
              autoComplete="username"
              value={claimUsername}
              onChange={(e) => { setClaimUsername(e.target.value); setError(""); }}
              placeholder="Choose your store username"
            />
          </Field>

          <Field label="New password">
            <input
              type="password"
              autoComplete="new-password"
              value={claimPassword}
              onChange={(e) => { setClaimPassword(e.target.value); setError(""); }}
              placeholder="Min 8 chars, upper, lower, number, symbol"
            />
          </Field>

          <Field label="Confirm new password">
            <input
              type="password"
              autoComplete="new-password"
              value={claimConfirmPassword}
              onChange={(e) => { setClaimConfirmPassword(e.target.value); setError(""); }}
              placeholder="Re-enter password"
            />
          </Field>

          {notice && <div className="state success-box" role="status">{notice}</div>}
          {error && <div className="state error" role="alert">{error}</div>}

          <button className="btn login-btn" type="submit" disabled={busy}>
            {busy ? "Completing..." : "Verify & complete onboarding"}
          </button>

          <div className="login-links">
            <button type="button" className="link-btn" onClick={() => { setStep("claim_request"); setError(""); setNotice(""); }}>
              Request new claim token
            </button>
            <button type="button" className="link-btn" onClick={onBackToSignIn}>
              Back to Sign In
            </button>
          </div>
        </form>
      </>
    );
  }

  if (step === "verify") {
    return (
      <>
        <h1>Verify Store Email</h1>
        <p className="muted" style={{ marginTop: 4, marginBottom: 18 }}>
          {registeredInfo
            ? <>Verify <strong>{registeredInfo.email}</strong> to activate <strong>{registeredInfo.store_name}</strong>.</>
            : "Enter your single-use email verification token to activate your store account."}
        </p>

        <form onSubmit={submitVerify} className="login-form" noValidate>
          <Field label="Verification token">
            <input
              type="text"
              value={verifyToken}
              onChange={(e) => { setVerifyToken(e.target.value); setError(""); }}
              placeholder="Paste verification token"
            />
          </Field>

          {notice && <div className="state success-box" role="status">{notice}</div>}
          {error && <div className="state error" role="alert">{error}</div>}

          <button className="btn login-btn" type="submit" disabled={busy}>
            {busy ? "Verifying..." : "Verify & activate store"}
          </button>

          <div className="note" style={{ marginTop: 0 }}>
            In local development without SMTP configured, activation emails are written to <code>backend/data/dev_outbox.json</code>.
          </div>

          <div className="login-links">
            <button type="button" className="link-btn" disabled={busy} onClick={resendEmail}>
              Resend verification email
            </button>
            <button type="button" className="link-btn" onClick={() => { setStep("form"); setError(""); setNotice(""); }}>
              Back to registration
            </button>
            <button type="button" className="link-btn" onClick={onBackToSignIn}>
              Return to Sign In
            </button>
          </div>
        </form>
      </>
    );
  }

  return (
    <>
      <h1>Register Store</h1>
      <p className="muted" style={{ marginTop: 4, marginBottom: 18 }}>
        Create an account for one of the four predefined PharmaMesh+ pharmacy stores. Email verification is required before signing in.
      </p>

      {loadingStores ? <Loading text="Loading stores..." /> : storesErr ? (
        <ErrorBox error={storesErr} onRetry={loadStores} />
      ) : (
        <form onSubmit={submitRegister} className="login-form" noValidate>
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
              placeholder="Choose store username"
            />
          </Field>

          <Field label="Registered email">
            <input
              type="email"
              autoComplete="email"
              value={email}
              onChange={(e) => { setEmail(e.target.value); setError(""); }}
              placeholder="e.g. central@pharmacy.com"
            />
          </Field>

          <Field label="Password">
            <div className="pw-wrap">
              <input
                type={showPw ? "text" : "password"}
                autoComplete="new-password"
                value={password}
                onChange={(e) => { setPassword(e.target.value); setError(""); }}
                placeholder="Min 8 chars, upper, lower, number, symbol"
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

          <Field label="Confirm password">
            <input
              type={showPw ? "text" : "password"}
              autoComplete="new-password"
              value={confirmPassword}
              onChange={(e) => { setConfirmPassword(e.target.value); setError(""); }}
              placeholder="Re-enter password"
            />
          </Field>

          {notice && <div className="state success-box" role="status">{notice}</div>}
          {error && <div className="state error" role="alert">{error}</div>}

          <button className="btn login-btn" type="submit" disabled={busy || !stores.length}>
            {busy ? "Registering..." : "Register"}
          </button>

          <div className="login-links">
            <button type="button" className="link-btn" onClick={onBackToSignIn}>
              Back to Sign In
            </button>
            <button type="button" className="link-btn" onClick={() => { setStep("claim_request"); setError(""); setNotice(""); }}>
              Claim preinitialized store
            </button>
            <button type="button" className="link-btn" onClick={() => { setStep("claim_complete"); setError(""); setNotice(""); }}>
              Enter claim token
            </button>
            <button type="button" className="link-btn" onClick={() => { setStep("verify"); setError(""); setNotice(""); }}>
              Have a verification token?
            </button>
          </div>
        </form>
      )}
    </>
  );
}
