import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "./api";

afterEach(() => {
  vi.restoreAllMocks();
});

describe("api client", () => {
  it("posts auto object category payload", async () => {
    const responseBody = {
      category: { id: 7, name: "水系", created_at: "2026-07-02T00:00:00Z", updated_at: "2026-07-02T00:00:00Z" },
      cost_diamonds: 1000,
      diamonds: 500,
      evaluated_count: 4,
      matched_count: 1,
      assigned_count: 1,
      matched_object_ids: [1]
    };
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => responseBody
    } as Response);

    await expect(api.autoClassifyObjectCategory("水系", "名字包含水")).resolves.toEqual(responseBody);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/object-categories/auto-classify",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({ name: "水系", requirement: "名字包含水" })
      })
    );
  });
});
