import React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { api, setAuthToken } from "../api.js";
import Login from "../pages/Login.jsx";
import Mesh from "../pages/Mesh.jsx";
import { AppCtx } from "../ui.jsx";

afterEach(() => {
  cleanup();
  setAuthToken("");
  window.localStorage.clear();
  window.location.hash = "";
  vi.restoreAllMocks();
});

describe("Login page", () => {
  it("loads stores, shows validation/backend errors, and signs in without writing tokens to localStorage", async () => {
    vi.spyOn(api, "authStores").mockResolvedValue([
      { id: 1, name: "PharmaMesh Store 1 - Central" },
      { id: 2, name: "PharmaMesh Store 2 - North" },
    ]);
    const loginSpy = vi.spyOn(api, "login")
      .mockRejectedValueOnce(new Error("Invalid store, username, or password."))
      .mockResolvedValueOnce({
        token: "tok-abc",
        username: "store1",
        expires_at: "2026-12-10T10:00:00",
        store: { id: 1, name: "PharmaMesh Store 1 - Central" },
      });
    const onLogin = vi.fn();

    render(<Login onLogin={onLogin} />);
    await screen.findByLabelText("Pharmacy store");

    fireEvent.change(screen.getByLabelText("Username"), { target: { value: "store1" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "wrong" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign in to store" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid store, username, or password.");
    expect(onLogin).not.toHaveBeenCalled();

    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "valid-secret" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign in to store" }));

    await waitFor(() => expect(loginSpy).toHaveBeenLastCalledWith({
      store_id: 1,
      username: "store1",
      password: "valid-secret",
    }));
    await waitFor(() => expect(onLogin).toHaveBeenCalledTimes(1));
    expect(window.localStorage.getItem("pharmamesh_auth_token")).toBeNull();
  });
});

describe("Mesh Transfers page", () => {
  it("renders overview, enforces source-only approval, and confirms before rejecting", async () => {
    vi.spyOn(api, "meshRecommendations").mockResolvedValue({
      recommendations: [
        {
          medicine_id: 1,
          medicine_name: "Paracetamol 500mg Tab",
          from_store_id: 1,
          from_store_name: "PharmaMesh Store 1 - Central",
          to_store_id: 2,
          to_store_name: "PharmaMesh Store 2 - North",
          batch_id: 10,
          batch_no: "B01",
          expiry_date: "2027-02-01",
          days_to_expiry: 54,
          quantity: 30,
          available_transferable_qty: 40,
          destination_shortage_qty: 35,
          distance_km: 8.5,
          receiver_days_of_cover: 2.5,
          value_saved: 360,
          reason: "Store 1 surplus matches Store 2 shortage.",
        },
      ],
      total_value_saved: 360,
      rules: { min_shelf_days_to_transfer: 21, target_cover_days: 14, transit_days: 1 },
    });
    vi.spyOn(api, "transfers").mockResolvedValue([
      {
        id: 7,
        status: "pending",
        quantity: 12,
        from_store_id: 2,
        from_store_name: "PharmaMesh Store 2 - North",
        to_store_id: 1,
        to_store_name: "PharmaMesh Store 1 - Central",
        batch_id: 22,
        batch_no: "B22",
        expiry_date: "2027-03-01",
        medicine_name: "Cetirizine 10mg Tab",
        value_at_cost: 96,
        created_at: "2026-12-09T09:00:00",
      },
    ]);
    const rejectSpy = vi.spyOn(api, "rejectTransfer").mockResolvedValue({ id: 7, status: "rejected" });
    const toast = vi.fn();
    const refresh = vi.fn();

    render(
      <AppCtx.Provider value={{
        currentStore: { id: 1, name: "PharmaMesh Store 1 - Central" },
        stores: [
          { id: 1, name: "PharmaMesh Store 1 - Central" },
          { id: 2, name: "PharmaMesh Store 2 - North" },
        ],
        medicines: [],
        toast,
        refresh,
        version: 0,
      }}>
        <Mesh />
      </AppCtx.Provider>,
    );

    expect(await screen.findByText("Paracetamol 500mg Tab")).toBeInTheDocument();
    expect(screen.getByText("Source approval needed")).toBeInTheDocument();

    // Incoming pending request shows Cancel (reject), opens confirm modal
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(await screen.findByRole("dialog")).toHaveTextContent("Reject transfer #7?");
    fireEvent.click(screen.getByRole("button", { name: "Yes, reject transfer" }));

    await waitFor(() => expect(rejectSpy).toHaveBeenCalledWith(7));
    await waitFor(() => expect(refresh).toHaveBeenCalled());
  });
});
