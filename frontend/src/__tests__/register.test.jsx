import React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { api, setAuthToken } from "../api.js";
import Login from "../pages/Login.jsx";

afterEach(() => {
  cleanup();
  setAuthToken("");
  vi.restoreAllMocks();
});

const FOUR_STORES = [
  { id: 1, name: "PharmaMesh Store 1 - Central" },
  { id: 2, name: "PharmaMesh Store 2 - North" },
  { id: 3, name: "PharmaMesh Store 3 - South" },
  { id: 4, name: "PharmaMesh Store 4 - West" },
];

describe("Store Registration flow", () => {
  it("validates fields, surfaces duplicate-store errors, and completes registration + email activation", async () => {
    vi.spyOn(api, "authStores").mockResolvedValue(FOUR_STORES);
    const registerSpy = vi.spyOn(api, "register")
      .mockRejectedValueOnce(new Error("An account is already registered for PharmaMesh Store 1 - Central. Please sign in or use Forgot Password."))
      .mockResolvedValueOnce({
        status: "verification_required",
        store_id: 2,
        store_name: "PharmaMesh Store 2 - North",
        username: "north_mgr",
        email: "north@pharmacy.test",
        message: "Registration created for PharmaMesh Store 2 - North. Verify north@pharmacy.test using the token sent to activate your account.",
      });
    const verifySpy = vi.spyOn(api, "verifyRegistration")
      .mockRejectedValueOnce(new Error("Verification token is invalid or has expired."))
      .mockResolvedValueOnce({
        status: "activated",
        store_id: 2,
        store_name: "PharmaMesh Store 2 - North",
        username: "north_mgr",
        email: "north@pharmacy.test",
        message: "PharmaMesh Store 2 - North account activated. You can now sign in.",
      });

    render(<Login onLogin={vi.fn()} />);
    await screen.findByLabelText("Pharmacy store");

    fireEvent.click(screen.getByRole("button", { name: "Register Store" }));
    expect(await screen.findByRole("heading", { name: "Register Store" })).toBeInTheDocument();

    // All 4 predefined stores appear in dropdown
    const storeSelect = screen.getByLabelText("Pharmacy store");
    expect(storeSelect.querySelectorAll("option")).toHaveLength(4);

    // Client-side password strength & confirmation checks
    fireEvent.change(screen.getByLabelText("Username"), { target: { value: "north_mgr" } });
    fireEvent.change(screen.getByLabelText("Registered email"), { target: { value: "north@pharmacy.test" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "weak" } });
    fireEvent.change(screen.getByLabelText("Confirm password"), { target: { value: "weak" } });
    fireEvent.click(screen.getByRole("button", { name: "Register" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/Password must include/);
    expect(registerSpy).not.toHaveBeenCalled();

    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "NorthStrong#1" } });
    fireEvent.change(screen.getByLabelText("Confirm password"), { target: { value: "Mismatch#1" } });
    fireEvent.click(screen.getByRole("button", { name: "Register" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Password and confirm password do not match.");
    expect(registerSpy).not.toHaveBeenCalled();

    // Duplicate registration for Store 1 shows helpful backend message
    fireEvent.change(screen.getByLabelText("Confirm password"), { target: { value: "NorthStrong#1" } });
    fireEvent.click(screen.getByRole("button", { name: "Register" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("already registered for PharmaMesh Store 1 - Central");

    // Register Store 2 -> succeeds and opens verification step
    fireEvent.change(storeSelect, { target: { value: "2" } });
    fireEvent.click(screen.getByRole("button", { name: "Register" }));
    await waitFor(() => expect(registerSpy).toHaveBeenLastCalledWith({
      store_id: 2,
      username: "north_mgr",
      email: "north@pharmacy.test",
      password: "NorthStrong#1",
    }));
    expect(await screen.findByRole("heading", { name: "Verify Store Email" })).toBeInTheDocument();

    // Invalid token error
    fireEvent.change(screen.getByLabelText("Verification token"), { target: { value: "bad-tok" } });
    fireEvent.click(screen.getByRole("button", { name: "Verify & activate store" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Verification token is invalid or has expired.");

    // Valid token activates and returns to Sign In
    fireEvent.change(screen.getByLabelText("Verification token"), { target: { value: "valid-reg-tok" } });
    fireEvent.click(screen.getByRole("button", { name: "Verify & activate store" }));
    await waitFor(() => expect(verifySpy).toHaveBeenCalledWith({ token: "valid-reg-tok" }));
    expect(await screen.findByRole("heading", { name: "Store Sign In" })).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("account activated");
    expect(screen.getByLabelText("Username")).toHaveValue("north_mgr");
  });

  it("supports claiming a preinitialized store via registered email verification", async () => {
    vi.spyOn(api, "authStores").mockResolvedValue(FOUR_STORES);
    const reqClaimSpy = vi.spyOn(api, "requestClaim").mockResolvedValue({
      status: "ok",
      message: "If this store has an unclaimed preinitialized account matching that registered email, an onboarding verification link has been sent.",
    });
    const completeClaimSpy = vi.spyOn(api, "completeClaim").mockResolvedValue({
      status: "claimed",
      store_id: 3,
      store_name: "PharmaMesh Store 3 - South",
      username: "south_owner",
      email: "south@pharmacy.test",
      message: "PharmaMesh Store 3 - South onboarding complete. Sign in with username 'south_owner'.",
    });

    render(<Login onLogin={vi.fn()} />);
    await screen.findByLabelText("Pharmacy store");

    fireEvent.click(screen.getByRole("button", { name: "Register Store" }));
    fireEvent.click(screen.getByRole("button", { name: "Claim preinitialized store" }));
    expect(await screen.findByRole("heading", { name: "Claim Preinitialized Store" })).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Pharmacy store"), { target: { value: "3" } });
    fireEvent.change(screen.getByLabelText("Registered store email"), { target: { value: "south@pharmacy.test" } });
    fireEvent.click(screen.getByRole("button", { name: "Send claim verification email" }));

    await waitFor(() => expect(reqClaimSpy).toHaveBeenCalledWith({
      store_id: 3,
      email: "south@pharmacy.test",
    }));
    expect(await screen.findByRole("heading", { name: "Complete Store Onboarding" })).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Claim verification token"), { target: { value: "claim-tok-999" } });
    fireEvent.change(screen.getByLabelText("Store username"), { target: { value: "south_owner" } });
    fireEvent.change(screen.getByLabelText("New password"), { target: { value: "SouthOwner#1" } });
    fireEvent.change(screen.getByLabelText("Confirm new password"), { target: { value: "SouthOwner#1" } });
    fireEvent.click(screen.getByRole("button", { name: "Verify & complete onboarding" }));

    await waitFor(() => expect(completeClaimSpy).toHaveBeenCalledWith({
      token: "claim-tok-999",
      username: "south_owner",
      new_password: "SouthOwner#1",
    }));
    expect(await screen.findByRole("heading", { name: "Store Sign In" })).toBeInTheDocument();
    expect(screen.getByLabelText("Username")).toHaveValue("south_owner");
  });

  it("allows direct onboarding using a local CLI claim token without email delivery", async () => {
    vi.spyOn(api, "authStores").mockResolvedValue(FOUR_STORES);
    const completeClaimSpy = vi.spyOn(api, "completeClaim").mockResolvedValue({
      status: "claimed",
      store_id: 1,
      store_name: "PharmaMesh Store 1 - Central",
      username: "central_owner",
      email: "owner1@local.test",
      message: "PharmaMesh Store 1 - Central onboarding complete. Sign in with username 'central_owner'.",
    });

    render(<Login onLogin={vi.fn()} />);
    await screen.findByLabelText("Pharmacy store");

    fireEvent.click(screen.getByRole("button", { name: "Register Store" }));
    fireEvent.click(screen.getByRole("button", { name: "Enter claim token" }));
    expect(await screen.findByRole("heading", { name: "Complete Store Onboarding" })).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Claim verification token"), { target: { value: "local-cli-tok-1" } });
    fireEvent.change(screen.getByLabelText("Store username"), { target: { value: "central_owner" } });
    fireEvent.change(screen.getByLabelText("New password"), { target: { value: "CentralOwner#1" } });
    fireEvent.change(screen.getByLabelText("Confirm new password"), { target: { value: "CentralOwner#1" } });
    fireEvent.click(screen.getByRole("button", { name: "Verify & complete onboarding" }));

    await waitFor(() => expect(completeClaimSpy).toHaveBeenCalledWith({
      token: "local-cli-tok-1",
      username: "central_owner",
      new_password: "CentralOwner#1",
    }));
    expect(await screen.findByRole("heading", { name: "Store Sign In" })).toBeInTheDocument();
    expect(screen.getByLabelText("Username")).toHaveValue("central_owner");
  });
});
