import "fake-indexeddb/auto";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../../api";
import type { GameObject, ObjectDetail } from "../../types";
import { loadObjectDetail } from "./objectDetailCache";

const DB_NAME = "herocraft";

const water: GameObject = {
  id: 1,
  name: "水",
  emoji: "💧",
  type: "element",
  is_banned: false,
  category_ids: [],
  created_at: "2026-07-14T00:00:00Z"
};

const steam: ObjectDetail = {
  id: 3,
  name: "蒸汽",
  emoji: "♨️",
  type: "element",
  description: "水受热后的气态形态。",
  is_banned: false,
  category_ids: [],
  created_at: "2026-07-14T00:00:00Z",
  craft_sources: [
    {
      operation: "add",
      ingredient_a: water,
      ingredient_b: {
        ...water,
        id: 2,
        name: "火",
        emoji: "🔥"
      }
    }
  ]
};

function deleteDb(): Promise<void> {
  return new Promise((resolve, reject) => {
    const request = indexedDB.deleteDatabase(DB_NAME);
    request.onsuccess = () => resolve();
    request.onerror = () => reject(request.error);
    request.onblocked = () => reject(new Error("IndexedDB delete was blocked"));
  });
}

beforeEach(async () => {
  await deleteDb();
});

afterEach(async () => {
  vi.restoreAllMocks();
  await deleteDb();
});

describe("object detail loading", () => {
  it("uses IndexedDB after the first request and overlays current object fields", async () => {
    const detailRequest = vi.spyOn(api, "objectDetail").mockResolvedValue(steam);

    expect(await loadObjectDetail(7, steam)).toEqual(steam);
    const updatedObject = { ...steam, category_ids: [9] };
    const cached = await loadObjectDetail(7, updatedObject);
    expect(cached).toEqual(expect.objectContaining({
      id: steam.id,
      name: steam.name,
      description: steam.description,
      category_ids: [9]
    }));
    expect(cached.craft_sources).toHaveLength(1);
    expect(cached.craft_sources[0]?.ingredient_a.id).toBe(water.id);
    expect(detailRequest).toHaveBeenCalledTimes(1);
  });

  it("deduplicates concurrent requests for the same player and object", async () => {
    let resolveDetail: ((detail: ObjectDetail) => void) | undefined;
    const detailRequest = vi.spyOn(api, "objectDetail").mockImplementation(
      () => new Promise<ObjectDetail>((resolve) => {
        resolveDetail = resolve;
      })
    );

    const first = loadObjectDetail(7, steam);
    const second = loadObjectDetail(7, steam);
    await vi.waitFor(() => expect(detailRequest).toHaveBeenCalledTimes(1));
    resolveDetail?.(steam);

    await expect(first).resolves.toEqual(steam);
    await expect(second).resolves.toEqual(steam);
    expect(detailRequest).toHaveBeenCalledTimes(1);
  });

  it("does not share player-scoped detail caches", async () => {
    const detailRequest = vi.spyOn(api, "objectDetail").mockResolvedValue(steam);

    await loadObjectDetail(7, steam);
    await loadObjectDetail(8, steam);

    expect(detailRequest).toHaveBeenCalledTimes(2);
  });
});
