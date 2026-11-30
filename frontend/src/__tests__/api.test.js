import { afterEach, describe, expect, it, vi } from "vitest";
import { api, ApiError } from "../api.js";

afterEach(() => vi.restoreAllMocks());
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
});
