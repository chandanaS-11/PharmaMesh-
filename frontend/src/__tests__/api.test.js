import { afterEach, describe, expect, it, vi } from "vitest";
import { api, ApiError, getAuthToken, setAuthToken, setUnauthorizedHandler } from "../api.js";

afterEach(() => {
  setUnauthorizedHandler(null);
  setAuthToken("");
  window.localStorage.clear();
  vi.restoreAllMocks();
});
const reply = (status, body) => vi.spyOn(globalThis, "fetch").mockResolvedValue({ ok: status < 400, status, json: async () => body });

describe("api client", () => {
  it("returns parsed JSON on success", async () => {
    reply(200, [{ id: 1 }]);
    expect(await api.stores()).toEqual([{ id: 1 }]);
  });
  it("turns backend business errors into readable messages and keeps details", async () => {
    reply(409, { error: "Not enough sellable stock for X", requested: 9, available: 2 });
    await expect(api.sell({ store_id: 1, items: [] })).rejects.toMatchObject({ message: "Not enough sellable stock for X", status: 409, data: { available: 2 } });
  });
  it("reads FastAPI validation errors", async () => {
    reply(422, { detail: [{ msg: "Input should be greater than 0" }] });
    await expect(api.receiveStock({})).rejects.toThrow("Input should be greater than 0");
  });
  it("explains when the backend is unreachable", async () => {
    vi.spyOn(globalThis, "fetch").mockRejectedValue(new TypeError("failed"));
    await expect(api.health()).rejects.toBeInstanceOf(ApiError);
    await expect(api.health()).rejects.toThrow(/Cannot reach the backend/);
  });
  it("builds query strings and skips empty values", async () => {
    const spy = reply(200, []);
    await api.inventory({ store_id: "", medicine_id: 3 });
    expect(spy.mock.calls[0][0]).toMatch(/\/inventory\?medicine_id=3$/);
  });
  it("sends cookies and CSRF header without persisting tokens in localStorage", async () => {
    const spy = reply(200, {
      token: "session-secret",
      username: "store1",
      store: { id: 1, name: "PharmaMesh Store 1 - Central" },
    });
    await api.login({ store_id: 1, username: "store1", password: "ValidPassword#1" });
    const fetchOpts = spy.mock.calls[0][1];
    expect(fetchOpts.credentials).toBe("include");
    expect(fetchOpts.headers["X-Requested-With"]).toBe("PharmaMesh");
    expect(window.localStorage.getItem("pharmamesh_auth_token")).toBeNull();
    expect(getAuthToken()).toBe("session-secret");
  });
  it("triggers unauthorized handler on 401 for authenticated endpoints only", async () => {
    const onUnauthorized = vi.fn();
    setUnauthorizedHandler(onUnauthorized);
    reply(401, { detail: "Session expired" });
    await expect(api.inventory()).rejects.toMatchObject({ status: 401 });
    expect(onUnauthorized).toHaveBeenCalledTimes(1);

    onUnauthorized.mockClear();
    reply(401, { detail: "Not signed in" });
    await expect(api.me()).rejects.toMatchObject({ status: 401 });
    expect(onUnauthorized).not.toHaveBeenCalled();
  });
});
