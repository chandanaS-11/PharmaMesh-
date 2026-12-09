import React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { api, setAuthToken } from "../api.js";
import App from "../App.jsx";
import Login from "../pages/Login.jsx";
import Settings from "../pages/Settings.jsx";
import { AppCtx } from "../ui.jsx";

afterEach(() => {
  cleanup();
  setAuthToken("");
  window.location.hash = "";
  vi.restoreAllMocks();
});

describe("Forgot password & reset flow in Login", () => {
  it("navigates to Forgot Password, sends reset request, and completes reset with token", async () => {
    vi.spyOn(api, "authStores").mockResolvedValue([{ id: 1, name: "PharmaMesh Store 1 - Central" }]);
    const forgotSpy = vi.spyOn(api, "forgotPassword").mockResolvedValue({
      status: "ok",
      message: "If a store account with a verified registered email matches those details, a password reset verification link has been sent.",
    });
    const verifyResetSpy = vi.spyOn(api, "verifyResetToken").mockResolvedValue({
      valid: true,
      store_id: 2,
      store_name: "PharmaMesh Store 2 - North",
      email_hint: "no***@pharmacy.test",
    });
    const resetSpy = vi.spyOn(api, "resetPassword").mockResolvedValue({
      status: "password_reset",
      message: "Password reset complete.",
    });

    render(<Login onLogin={vi.fn()} />);
    await screen.findByLabelText("Pharmacy store");

    fireEvent.click(screen.getByRole("button", { name: "Forgot password?" }));
    fireEvent.change(screen.getByLabelText("Username or verified store email"), { target: { value: "north@pharmacy.test" } });
    fireEvent.click(screen.getByRole("button", { name: "Send reset instructions" }));

    await waitFor(() => expect(forgotSpy).toHaveBeenCalledWith({
      identifier: "north@pharmacy.test",
      store_id: null,
    }));
    expect(await screen.findByRole("status")).toHaveTextContent("If a store account with a verified registered email");

    fireEvent.click(screen.getByRole("button", { name: "Enter reset token" }));
    fireEvent.change(screen.getByLabelText("Reset verification token"), { target: { value: "reset-tok-xyz123" } });
    fireEvent.click(screen.getByRole("button", { name: "Verify token" }));

    await waitFor(() => expect(verifyResetSpy).toHaveBeenCalledWith({ token: "reset-tok-xyz123" }));
    expect(await screen.findByRole("status")).toHaveTextContent("PharmaMesh Store 2 - North");

    fireEvent.change(screen.getByLabelText("New password"), { target: { value: "NewStrong#99" } });
    fireEvent.change(screen.getByLabelText("Confirm new password"), { target: { value: "NewStrong#99" } });
    fireEvent.click(screen.getByRole("button", { name: "Reset password" }));

    await waitFor(() => expect(resetSpy).toHaveBeenCalledWith({
      token: "reset-tok-xyz123",
      new_password: "NewStrong#99",
    }));
    expect(await screen.findByRole("status")).toHaveTextContent("Password reset complete.");
  });
});

describe("First-login password change gate", () => {
  it("requires password change before entering the store dashboard", async () => {
    vi.spyOn(api, "me").mockResolvedValue({
      username: "store1",
      email: "store1@pharmamesh.local",
      email_verified: false,
      must_change_password: true,
      expires_at: "2026-12-10T10:00:00",
      store: { id: 1, name: "PharmaMesh Store 1 - Central", latitude: 28.63, longitude: 77.22 },
    });
    const changeSpy = vi.spyOn(api, "changePassword").mockResolvedValue({
      status: "password_updated",
      token: "rotated-session-token",
      expires_at: "2026-12-10T12:00:00",
      must_change_password: false,
    });
    vi.spyOn(api, "stores").mockResolvedValue([{ id: 1, name: "PharmaMesh Store 1 - Central" }]);
    vi.spyOn(api, "medicines").mockResolvedValue([]);
    vi.spyOn(api, "health").mockResolvedValue({ status: "ok" });
    vi.spyOn(api, "alerts").mockResolvedValue({ count: 0, alerts: [] });
    vi.spyOn(api, "summary").mockResolvedValue({
      stores: 1, medicines: 0, total_units: 0, stock_value: 0, near_expiry_value: 0, expired_value: 0,
      alerts_total: 0, alerts_by_type: {}, critical_alerts: 0, pending_transfers: 0,
      sales_today: 0, sales_last_7_days: 0, per_store: [], by_category: [],
    });
    vi.spyOn(api, "salesTrend").mockResolvedValue([]);
    vi.spyOn(api, "meshRecommendations").mockResolvedValue({ recommendations: [], total_value_saved: 0 });

    render(<App />);
    expect(await screen.findByText("Set New Store Password")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Current / temporary password"), { target: { value: "Temp#1234" } });
    fireEvent.change(screen.getByLabelText("New password"), { target: { value: "StrongNew#123" } });
    fireEvent.change(screen.getByLabelText("Confirm new password"), { target: { value: "StrongNew#123" } });
    fireEvent.click(screen.getByRole("button", { name: "Save password & continue" }));

    await waitFor(() => expect(changeSpy).toHaveBeenCalledWith({
      current_password: "Temp#1234",
      new_password: "StrongNew#123",
    }));
    expect(window.localStorage.getItem("pharmamesh_auth_token")).toBeNull();
    expect(await screen.findByText("Dashboard")).toBeInTheDocument();
  });
});

describe("Settings page", () => {
  it("supports changing password and requesting + verifying email", async () => {
    const updateSession = vi.fn();
    const toast = vi.fn();
    const logout = vi.fn();

    const changeSpy = vi.spyOn(api, "changePassword").mockResolvedValue({
      status: "password_updated",
      token: "fresh-tok",
      expires_at: "2026-12-10T15:00:00",
      must_change_password: false,
    });
    const reqEmailSpy = vi.spyOn(api, "requestEmailChange").mockResolvedValue({
      status: "verification_sent",
      pending_email: "manager@central.test",
      message: "Verification instructions sent to manager@central.test.",
    });
    const verifyEmailSpy = vi.spyOn(api, "verifyEmail").mockResolvedValue({
      status: "email_verified",
      email: "manager@central.test",
      email_verified: true,
      pending_email: null,
    });

    render(
      <AppCtx.Provider value={{
        currentStore: { id: 1, name: "PharmaMesh Store 1 - Central", latitude: 28.63, longitude: 77.22 },
        account: {
          username: "store1",
          email: "store1@pharmamesh.local",
          email_verified: false,
          pending_email: null,
          expires_at: "2026-12-10T10:00:00",
        },
        updateSession,
        toast,
        logout,
      }}>
        <Settings />
      </AppCtx.Provider>,
    );

    expect(screen.getByText("Store Settings")).toBeInTheDocument();
    expect(screen.getAllByText("Unverified").length).toBeGreaterThan(0);

    // Change password
    fireEvent.change(screen.getByLabelText("Current password"), { target: { value: "OldPass#1" } });
    fireEvent.change(screen.getByLabelText("New password"), { target: { value: "NewPass#22" } });
    fireEvent.change(screen.getByLabelText("Confirm new password"), { target: { value: "NewPass#22" } });
    fireEvent.click(screen.getByRole("button", { name: "Update password" }));

    await waitFor(() => expect(changeSpy).toHaveBeenCalledWith({
      current_password: "OldPass#1",
      new_password: "NewPass#22",
    }));

    // Request and verify email change
    fireEvent.change(screen.getByLabelText("Email address to register / verify"), { target: { value: "manager@central.test" } });
    fireEvent.change(screen.getByLabelText("Confirm current password"), { target: { value: "NewPass#22" } });
    fireEvent.click(screen.getByRole("button", { name: "Send verification email" }));

    await waitFor(() => expect(reqEmailSpy).toHaveBeenCalledWith({
      new_email: "manager@central.test",
      current_password: "NewPass#22",
    }));

    fireEvent.change(screen.getByLabelText("Verification token"), { target: { value: "verify-tok-123" } });
    fireEvent.click(screen.getByRole("button", { name: "Verify email address" }));

    await waitFor(() => expect(verifyEmailSpy).toHaveBeenCalledWith({ token: "verify-tok-123" }));
    expect(updateSession).toHaveBeenCalledWith({
      email: "manager@central.test",
      email_verified: true,
      pending_email: null,
    });
  });
});

describe("App session routing & auth guards", () => {
  const mockDashboardDeps = () => {
    vi.spyOn(api, "stores").mockResolvedValue([{ id: 1, name: "PharmaMesh Store 1 - Central" }]);
    vi.spyOn(api, "medicines").mockResolvedValue([]);
    vi.spyOn(api, "health").mockResolvedValue({ status: "ok" });
    vi.spyOn(api, "alerts").mockResolvedValue({ count: 0, alerts: [] });
    vi.spyOn(api, "summary").mockResolvedValue({
      stores: 1, medicines: 0, total_units: 0, stock_value: 0, near_expiry_value: 0, expired_value: 0,
      alerts_total: 0, alerts_by_type: {}, critical_alerts: 0, pending_transfers: 0,
      sales_today: 0, sales_last_7_days: 0, per_store: [], by_category: [],
    });
    vi.spyOn(api, "salesTrend").mockResolvedValue([]);
    vi.spyOn(api, "meshRecommendations").mockResolvedValue({ recommendations: [], total_value_saved: 0 });
    vi.spyOn(api, "inventory").mockResolvedValue([]);
  };

  it("redirects unauthenticated users from protected routes to login and restores intended page after sign-in", async () => {
    window.location.hash = "#inventory";
    vi.spyOn(api, "me").mockRejectedValue(Object.assign(new Error("Not authenticated"), { status: 401 }));
    vi.spyOn(api, "authStores").mockResolvedValue([{ id: 1, name: "PharmaMesh Store 1 - Central" }]);
    vi.spyOn(api, "login").mockResolvedValue({
      username: "store1",
      email: "store1@pharmamesh.local",
      email_verified: true,
      must_change_password: false,
      expires_at: "2026-12-10T10:00:00",
      store: { id: 1, name: "PharmaMesh Store 1 - Central", latitude: 28.63, longitude: 77.22 },
    });
    mockDashboardDeps();

    render(<App />);
    expect(await screen.findByText("Store Sign In")).toBeInTheDocument();
    expect(window.location.hash).toBe("#login");

    fireEvent.change(screen.getByLabelText("Username"), { target: { value: "store1" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "StrongPass#1" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign in to store" }));

    await waitFor(() => expect(window.location.hash).toBe("#inventory"));
    expect(await screen.findByRole("heading", { name: /Inventory/i })).toBeInTheDocument();
  });

  it("redirects authenticated users away from #login to #dashboard and logs out cleanly", async () => {
    window.location.hash = "#login";
    vi.spyOn(api, "me").mockResolvedValue({
      username: "store1",
      email: "store1@pharmamesh.local",
      email_verified: true,
      must_change_password: false,
      expires_at: "2026-12-10T10:00:00",
      store: { id: 1, name: "PharmaMesh Store 1 - Central", latitude: 28.63, longitude: 77.22 },
    });
    vi.spyOn(api, "authStores").mockResolvedValue([{ id: 1, name: "PharmaMesh Store 1 - Central" }]);
    const logoutSpy = vi.spyOn(api, "logout").mockResolvedValue({ status: "logged_out" });
    mockDashboardDeps();

    render(<App />);
    expect(await screen.findByText("Dashboard")).toBeInTheDocument();
    expect(window.location.hash).toBe("#dashboard");

    fireEvent.click(screen.getByRole("button", { name: "Log out" }));
    await waitFor(() => expect(logoutSpy).toHaveBeenCalledTimes(1));
    expect(await screen.findByText("Store Sign In")).toBeInTheDocument();
    expect(window.location.hash).toBe("#login");
  });

  it("handles 401 session expiration by clearing session and redirecting to login with notice", async () => {
    window.location.hash = "#dashboard";
    vi.spyOn(api, "me").mockResolvedValue({
      username: "store1",
      email: "store1@pharmamesh.local",
      email_verified: true,
      must_change_password: false,
      expires_at: "2026-12-10T10:00:00",
      store: { id: 1, name: "PharmaMesh Store 1 - Central", latitude: 28.63, longitude: 77.22 },
    });
    vi.spyOn(api, "authStores").mockResolvedValue([{ id: 1, name: "PharmaMesh Store 1 - Central" }]);
    mockDashboardDeps();

    render(<App />);
    expect(await screen.findByText("Dashboard")).toBeInTheDocument();

    // Restore inventory spy and return 401 from fetch to simulate server-side session expiry
    vi.restoreAllMocks();
    vi.spyOn(api, "authStores").mockResolvedValue([{ id: 1, name: "PharmaMesh Store 1 - Central" }]);
    vi.spyOn(globalThis, "fetch").mockResolvedValue({
      ok: false,
      status: 401,
      json: async () => ({ detail: "Session expired" }),
    });

    fireEvent.click(screen.getByRole("button", { name: "Inventory" }));
    expect(await screen.findByText("Your session expired or was signed out. Please sign in again.")).toBeInTheDocument();
    expect(window.location.hash).toBe("#login");
  });
});

describe("Forgot username flow in Login", () => {
  it("opens Forgot Username?, validates email, submits recovery request, and keeps message generic", async () => {
    vi.spyOn(api, "authStores").mockResolvedValue([
      { id: 1, name: "PharmaMesh Store 1 - Central" },
      { id: 2, name: "PharmaMesh Store 2 - North" },
    ]);
    const forgotUserSpy = vi.spyOn(api, "forgotUsername").mockResolvedValue({
      status: "ok",
      message: "If a store account with that verified registered email exists, your username has been sent to that email address.",
    });

    render(<Login onLogin={vi.fn()} />);
    await screen.findByLabelText("Pharmacy store");

    fireEvent.click(screen.getByRole("button", { name: "Forgot Username?" }));
    expect(screen.getByRole("heading", { name: "Forgot Username" })).toBeInTheDocument();
    expect(window.location.hash).toBe("#forgot-username");

    fireEvent.change(screen.getByLabelText("Verified registered email"), { target: { value: "bad-email" } });
    fireEvent.click(screen.getByRole("button", { name: "Send username reminder" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Enter your verified registered store email address.");
    expect(forgotUserSpy).not.toHaveBeenCalled();

    fireEvent.change(screen.getByLabelText("Verified registered email"), { target: { value: "central@pharmacy.test" } });
    fireEvent.click(screen.getByRole("button", { name: "Send username reminder" }));

    await waitFor(() => expect(forgotUserSpy).toHaveBeenCalledWith({
      email: "central@pharmacy.test",
      store_id: null,
    }));
    expect(await screen.findByRole("status")).toHaveTextContent(
      "If a store account with that verified registered email exists, your username has been sent to that email address.",
    );
  });
});
