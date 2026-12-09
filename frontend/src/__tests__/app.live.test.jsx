/**
 * End-to-end test: renders the real React app and talks to the REAL running backend.
 * Run with:  npm run test:live   (after starting backend and setting LIVE_USERNAME / LIVE_PASSWORD)
 * Skipped automatically when LIVE is not set, so plain `npm test` needs no backend.
 */
import React from "react";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import App from "../App.jsx";
import { setAuthToken } from "../api.js";

const live = process.env.LIVE ? describe : describe.skip;
const T = { timeout: 60000 };
afterEach(() => { cleanup(); window.location.hash = ""; setAuthToken(""); });
const nav = (label) => fireEvent.click(within(document.querySelector(".nav")).getByText(label, { exact: false }));

async function signInIfNeeded() {
  if (!screen.queryByLabelText("Username")) return;
  const username = process.env.LIVE_USERNAME || "store1";
  const password = process.env.LIVE_PASSWORD || "";
  if (!password) {
    throw new Error("Set LIVE_PASSWORD (and optionally LIVE_USERNAME) to run live E2E tests.");
  }
  fireEvent.change(screen.getByLabelText("Username"), { target: { value: username } });
  fireEvent.change(screen.getByLabelText("Password"), { target: { value: password } });
  fireEvent.click(screen.getByRole("button", { name: "Sign in to store" }));
}

live("PharmaMesh+ app against the live backend", () => {
  beforeEach(() => { setAuthToken(""); });

  it("shows the dashboard with real numbers", async () => {
    render(<App />);
    await screen.findByLabelText("Username", {}, T);
    await signInIfNeeded();
    expect(await screen.findByText("Stock value (at cost)", {}, T)).toBeInTheDocument();
    expect(await screen.findByText("API connected", {}, T)).toBeInTheDocument();
    expect(screen.getByText("Biggest mesh opportunities")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText(/recommended transfers could save/)).toBeInTheDocument(), T);
  });

  it("1. inventory lists batches with expiry and can be filtered", async () => {
    render(<App />);
    await screen.findByText("Stock value (at cost)", {}, T);
    nav("Inventory");
    await screen.findByText("Batch-wise inventory", {}, T);
    await waitFor(() => expect(screen.getByText(/batch lines/)).toBeInTheDocument(), T);
    const before = screen.getByText(/batch lines/).textContent;
    fireEvent.click(screen.getByText("Expired"));
    await waitFor(() => expect(screen.getByText(/batch lines/).textContent).not.toBe(before));
    expect(screen.getAllByText(/Expired \d+d ago/).length).toBeGreaterThan(0);
  });

  it("2. FEFO billing: sells, shows batch used, and rejects an oversell safely", async () => {
    render(<App />);
    await screen.findByText("Stock value (at cost)", {}, T);
    nav("Billing");
    await screen.findByText("New sale", {}, T);
    await waitFor(() => expect(within(screen.getByLabelText("Medicine")).getAllByRole("option")[1].textContent).toMatch(/in stock/), T);
    fireEvent.change(screen.getByLabelText("Medicine"), { target: { value: "1" } });
    fireEvent.click(screen.getByText("Add"));
    fireEvent.click(screen.getByText("Complete sale"));
    expect(await screen.findByText(/Total: /, {}, T)).toBeInTheDocument();
    expect(screen.getByText(/FEFO: earliest-expiry batches are used first/)).toBeInTheDocument();
    // oversell
    fireEvent.change(screen.getByLabelText("Medicine"), { target: { value: "1" } });
    fireEvent.change(screen.getByLabelText("Quantity"), { target: { value: "999999" } });
    fireEvent.click(screen.getByText("Add"));
    fireEvent.click(screen.getByText("Complete sale"));
    expect(await screen.findByText(/Bill not completed/, {}, T)).toBeInTheDocument();
    expect(screen.getByText(/Nothing was deducted/)).toBeInTheDocument();
  });

  it("3. alerts page lists and filters alerts", async () => {
    render(<App />);
    await screen.findByText("Stock value (at cost)", {}, T);
    nav("Alerts");
    await waitFor(() => expect(screen.getByText(/^\d+ alerts$/)).toBeInTheDocument(), T);
    const all = parseInt(screen.getByText(/^\d+ alerts$/).textContent);
    expect(all).toBeGreaterThan(5);
    fireEvent.click(within(document.querySelector(".chips")).getByText("Expired"));
    await waitFor(() => expect(parseInt(screen.getByText(/^\d+ alerts$/).textContent)).toBeLessThan(all), T);
  });

  it("4. forecast page draws a forecast and shows model comparison", async () => {
    render(<App />);
    await screen.findByText("Stock value (at cost)", {}, T);
    nav("Forecast");
    expect(await screen.findByText("Forecast, next 7 days", {}, T)).toBeInTheDocument();
    expect(await screen.findByText(/How good is the model/, {}, T)).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText("xgboost")).toBeInTheDocument(), T);
    expect(screen.getByText("moving average 14")).toBeInTheDocument();
  });

  it("5. reorder recommendations are listed", async () => {
    render(<App />);
    await screen.findByText("Stock value (at cost)", {}, T);
    nav("Reorder");
    await waitFor(() => expect(screen.getByText(/medicines need ordering/)).toBeInTheDocument(), T);
    expect(screen.getAllByText(/Critical|Urgent|Soon/).length).toBeGreaterThan(0);
  });

  it("6. anomaly detection lists spikes", async () => {
    render(<App />);
    await screen.findByText("Stock value (at cost)", {}, T);
    nav("Anomalies");
    await waitFor(() => expect(screen.getByText("Anomalies found")).toBeInTheDocument(), T);
    expect(screen.getAllByText("Sudden spike").length).toBeGreaterThan(0);
  });

  it("7. mesh: recommended transfer can be approved and then appears as approved", async () => {
    render(<App />);
    await screen.findByText("Stock value (at cost)", {}, T);
    nav("Mesh");
    await waitFor(() => expect(screen.getAllByText("Approve now").length).toBeGreaterThan(0), T);
    const before = screen.getAllByText("Approve now").length;
    fireEvent.click(screen.getAllByText("Approve now")[0]);
    expect(await screen.findByText(/Transfer approved:/, {}, T)).toBeInTheDocument();
    await waitFor(() => expect(screen.getAllByText("approved").length).toBeGreaterThan(0), T);
    await waitFor(() => expect(screen.getAllByText("Approve now").length).toBeLessThanOrEqual(before), T);
  });
});
