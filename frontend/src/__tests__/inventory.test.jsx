import React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { api } from "../api.js";
import Inventory from "../pages/Inventory.jsx";
import { AppCtx } from "../ui.jsx";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe("inventory receiving form", () => {
  it("validates the required values and refreshes the list with a success message", async () => {
    const newBatch = {
      store_id: 1,
      store_name: "PharmaMesh Main",
      medicine_name: "Ambroxol Syrup 100ml",
      batch_no: "TEST20261118B",
      expiry_date: "2027-11-18",
      days_to_expiry: 100,
      quantity: 10,
      value_at_cost: 450,
      batch_id: 99,
      expired: false,
    };
    const inventory = vi.spyOn(api, "inventory")
      .mockResolvedValueOnce([])
      .mockResolvedValueOnce([newBatch]);
    const receiveStock = vi.spyOn(api, "receiveStock").mockResolvedValue({
      batch_no: "TEST20261118B",
      quantity_now: 10,
    });
    const toast = vi.fn();
    const refresh = vi.fn();

    render(
      <AppCtx.Provider value={{
        stores: [{ id: 1, name: "PharmaMesh Main" }],
        medicines: [{ id: 1, name: "Ambroxol Syrup 100ml" }],
        toast,
        refresh,
        version: 0,
      }}>
        <Inventory />
      </AppCtx.Provider>,
    );

    await screen.findByText("No batches match your filters.");
    fireEvent.click(screen.getByRole("button", { name: "+ Receive stock" }));

    const form = within(screen.getByText("Receive a new batch").closest("section"));
    const fields = {
      store: form.getByLabelText("Store"),
      medicine: form.getByLabelText("Medicine"),
      batch: form.getByLabelText("Batch number"),
      expiry: form.getByLabelText("Expiry date"),
      cost: form.getByLabelText("Cost price"),
      mrp: form.getByLabelText("MRP"),
      quantity: form.getByLabelText("Quantity"),
    };
    const validValues = {
      store: "1",
      medicine: "1",
      batch: "TEST20261118B",
      expiry: "2027-11-18",
      cost: "45",
      mrp: "78",
      quantity: "10",
    };
    const receiveButton = screen.getByRole("button", { name: "Receive stock" });
    expect(receiveButton).toBeDisabled();

    const change = (field, value) => fireEvent.change(fields[field], { target: { value } });
    Object.entries(validValues).forEach(([field, value]) => change(field, value));
    expect(receiveButton).toBeEnabled();

    const now = new Date();
    const localToday = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
    const invalidValues = [
      ["store", ""],
      ["medicine", ""],
      ["batch", "  "],
      ["expiry", localToday],
      ["cost", "0"],
      ["mrp", "44"],
      ["quantity", "1.5"],
    ];
    for (const [field, invalidValue] of invalidValues) {
      change(field, invalidValue);
      expect(receiveButton).toBeDisabled();
      change(field, validValues[field]);
      expect(receiveButton).toBeEnabled();
    }

    fireEvent.click(receiveButton);
    await waitFor(() => expect(receiveStock).toHaveBeenCalledWith({
      store_id: 1,
      medicine_id: 1,
      batch_no: "TEST20261118B",
      expiry_date: validValues.expiry,
      cost_price: 45,
      mrp: 78,
      quantity: 10,
    }));
    await waitFor(() => expect(toast).toHaveBeenCalledWith(
      "Received. Batch TEST20261118B now holds 10 units.",
      "success",
    ));
    await waitFor(() => expect(inventory).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(
      within(screen.getByRole("table")).getByText("Ambroxol Syrup 100ml"),
    ).toBeInTheDocument());
    expect(refresh).toHaveBeenCalledTimes(1);
  });
});
