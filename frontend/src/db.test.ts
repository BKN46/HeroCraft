import "fake-indexeddb/auto";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import {
  addCachedObjectCraftSource,
  cacheObjectDetail,
  cacheObjects,
  cacheRecipe,
  deleteCachedObject,
  exportDiscovery,
  listCachedObjects,
  localRecipeKey,
  readCachedObjectDetail,
  readCachedRecipe,
  replaceCachedObjects,
  readMeta,
  readObjectFavorites,
  writeMeta,
  writeObjectFavorites
} from "./db";
import type { GameObject, ObjectDetail } from "./types";
import { sortObjectsByEmoji, type LegacyGameObject } from "./gameRules";

const DB_NAME = "herocraft";

const water: GameObject = {
  id: 1,
  name: "水",
  emoji: "💧",
  type: "element",
  is_banned: false,
  ban_reason: null,
  banned_at: null,
  banned_by_user_id: null,
  category_ids: [],
  discovery_method: null,
  is_first_discoverer: false,
  created_at: "2026-06-30T00:00:00Z"
};

const fire: GameObject = {
  id: 2,
  name: "火",
  emoji: "🔥",
  type: "element",
  is_banned: false,
  ban_reason: null,
  banned_at: null,
  banned_by_user_id: null,
  category_ids: [],
  discovery_method: null,
  is_first_discoverer: false,
  created_at: "2026-06-30T00:00:00Z"
};

const stormBlade: GameObject = {
  id: 3,
  name: "Storm Blade",
  emoji: "🗡️",
  type: "equipment",
  is_banned: false,
  ban_reason: null,
  banned_at: null,
  banned_by_user_id: null,
  category_ids: [7],
  discovery_method: null,
  is_first_discoverer: false,
  created_at: "2026-06-30T00:00:00Z"
};

const stormBladeDetail: ObjectDetail = {
  ...stormBlade,
  craft_sources: [
    {
      operation: "add",
      ingredient_a: water,
      ingredient_b: fire
    }
  ]
};

const legacyHuman: LegacyGameObject = {
  id: 5,
  name: "人",
  emoji: "🧍",
  type: "character",
  is_banned: false,
  ban_reason: null,
  banned_at: null,
  banned_by_user_id: null,
  discovery_method: null,
  is_first_discoverer: false,
  created_at: "2026-06-30T00:00:00Z"
};

function deleteDb(): Promise<void> {
  return new Promise((resolve, reject) => {
    const request = indexedDB.deleteDatabase(DB_NAME);
    request.onsuccess = () => resolve();
    request.onerror = () => reject(request.error);
    request.onblocked = () => reject(new Error("IndexedDB delete was blocked"));
  });
}

function createLegacyDb(objects: LegacyGameObject[]): Promise<void> {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(DB_NAME, 1);
    request.onupgradeneeded = () => {
      const db = request.result;
      const store = db.createObjectStore("objects", { keyPath: "id" });
      store.createIndex("type", "type", { unique: false });
      store.createIndex("name", "name", { unique: false });
      db.createObjectStore("meta", { keyPath: "key" });
    };
    request.onsuccess = () => {
      const db = request.result;
      const tx = db.transaction(["objects"], "readwrite");
      const store = tx.objectStore("objects");
      objects.forEach((object) => store.put(object));
      tx.oncomplete = () => {
        db.close();
        resolve();
      };
      tx.onerror = () => {
        db.close();
        reject(tx.error);
      };
    };
    request.onerror = () => reject(request.error);
  });
}

function objectStoreIndexNames(): Promise<string[]> {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(DB_NAME);
    request.onsuccess = () => {
      const db = request.result;
      const tx = db.transaction(["objects"], "readonly");
      const names = Array.from(tx.objectStore("objects").indexNames);
      tx.oncomplete = () => {
        db.close();
        resolve(names);
      };
      tx.onerror = () => {
        db.close();
        reject(tx.error);
      };
    };
    request.onerror = () => reject(request.error);
  });
}

beforeEach(async () => {
  await deleteDb();
});

afterEach(async () => {
  await deleteDb();
});

describe("IndexedDB object cache", () => {
  it("stores cached objects and returns them sorted by emoji", async () => {
    await cacheObjects([stormBlade, water]);

    expect(await listCachedObjects()).toEqual([water, stormBlade]);
  });

  it("normalizes legacy character objects when reading cached rows", async () => {
    await createLegacyDb([legacyHuman]);

    expect(await listCachedObjects()).toEqual([{ ...legacyHuman, type: "creature", category_ids: [] }]);
  });

  it("updates existing objects by id", async () => {
    await cacheObjects([water]);
    await cacheObjects([{ ...water, name: "清泉", emoji: "🌊" }]);

    expect(await listCachedObjects()).toEqual([{ ...water, name: "清泉", emoji: "🌊" }]);
  });

  it("preserves cached object category ids", async () => {
    await cacheObjects([stormBlade]);

    expect((await listCachedObjects())[0]?.category_ids).toEqual([7]);
  });

  it("deletes a cached object by id", async () => {
    await cacheObjects([stormBlade, water]);
    await deleteCachedObject(stormBlade.id);

    expect(await listCachedObjects()).toEqual([water]);
  });

  it("replaces the whole cached object set", async () => {
    await cacheObjects([stormBlade, water]);
    await replaceCachedObjects([water]);

    expect(await listCachedObjects()).toEqual([water]);
  });

  it("clears cached objects when replacing with an empty set", async () => {
    await cacheObjects([stormBlade, water]);
    await replaceCachedObjects([]);

    expect(await listCachedObjects()).toEqual([]);
  });

  it("allows empty cache writes without creating rows", async () => {
    await cacheObjects([]);

    expect(await listCachedObjects()).toEqual([]);
  });

  it("writes large object sets in batches", async () => {
    const many = Array.from({ length: 123 }, (_, index) => ({
      id: index + 10,
      name: `对象-${index}`,
      emoji: "✨",
      type: "item" as const,
      is_banned: false,
      ban_reason: null,
      banned_at: null,
      banned_by_user_id: null,
      category_ids: [],
      discovery_method: null,
      is_first_discoverer: false,
      created_at: "2026-06-30T00:00:00Z"
    }));

    await cacheObjects([...many].reverse(), { chunkSize: 17 });

    const cached = await listCachedObjects();
    expect(cached).toHaveLength(123);
    expect(cached.map((item) => item.id)).toEqual(sortObjectsByEmoji(many).map((item) => item.id));
  });

  it("upgrades legacy v1 caches without losing objects", async () => {
    await createLegacyDb([water]);

    expect(await listCachedObjects()).toEqual([water]);
    expect(await readMeta<number>("client_schema_version")).toBe(5);
    expect(await objectStoreIndexNames()).toContain("type_name");
  });
});

describe("IndexedDB recipe cache", () => {
  it("uses orderless keys for add and directional keys for subtract", () => {
    expect(localRecipeKey("add", 9, 3)).toBe("add:3:9");
    expect(localRecipeKey("subtract", 9, 3)).toBe("subtract:9:3");
  });

  it("stores successful add recipes orderlessly", async () => {
    await cacheRecipe({ operation: "add", ingredientIds: [fire.id, water.id], success: true, result: stormBlade });

    const recipe = await readCachedRecipe("add", water.id, fire.id);
    expect(recipe?.success).toBe(true);
    if (recipe?.success) {
      expect(recipe.result).toEqual(stormBlade);
      expect(recipe.ingredient_a_id).toBe(water.id);
      expect(recipe.ingredient_b_id).toBe(fire.id);
    }
  });

  it("stores failed recipes and keeps subtract direction", async () => {
    await cacheRecipe({
      operation: "subtract",
      ingredientIds: [fire.id, water.id],
      success: false,
      failure_reason: "无法形成有依据的新对象。"
    });

    const forward = await readCachedRecipe("subtract", fire.id, water.id);
    const reversed = await readCachedRecipe("subtract", water.id, fire.id);
    expect(forward?.success).toBe(false);
    if (forward && !forward.success) expect(forward.failure_reason).toBe("无法形成有依据的新对象。");
    expect(reversed).toBeNull();
  });
});

describe("IndexedDB object detail cache", () => {
  it("stores details per player", async () => {
    await cacheObjectDetail(11, stormBladeDetail);

    expect(await readCachedObjectDetail(11, stormBlade.id)).toEqual(stormBladeDetail);
    expect(await readCachedObjectDetail(12, stormBlade.id)).toBeNull();
  });

  it("adds a newly used craft source to an existing detail", async () => {
    await cacheObjectDetail(11, stormBladeDetail);
    await addCachedObjectCraftSource(11, { ...stormBlade, description: "更新后的详情" }, {
      operation: "subtract",
      ingredient_a: fire,
      ingredient_b: water
    });

    const cached = await readCachedObjectDetail(11, stormBlade.id);
    expect(cached?.description).toBe("更新后的详情");
    expect(cached?.craft_sources).toHaveLength(2);
    expect(cached?.craft_sources[1]).toEqual({
      operation: "subtract",
      ingredient_a: fire,
      ingredient_b: water
    });
  });

  it("does not create an incomplete detail when only a craft result is available", async () => {
    await addCachedObjectCraftSource(11, stormBlade, {
      operation: "add",
      ingredient_a: water,
      ingredient_b: fire
    });

    expect(await readCachedObjectDetail(11, stormBlade.id)).toBeNull();
  });
});

describe("IndexedDB meta store", () => {
  it("returns null for missing metadata and persists arbitrary values", async () => {
    expect(await readMeta("object_favorites_v1")).toBeNull();

    const favorites = [1, 3];
    await writeMeta("object_favorites_v1", favorites);

    expect(await readMeta<typeof favorites>("object_favorites_v1")).toEqual(favorites);
  });

  it("overwrites metadata by key", async () => {
    await writeMeta("last_sync_at", "2026-06-30T00:00:00Z");
    await writeMeta("last_sync_at", "2026-06-30T01:00:00Z");

    expect(await readMeta<string>("last_sync_at")).toBe("2026-06-30T01:00:00Z");
  });

  it("persists object favorites as sanitized ids", async () => {
    expect(await readObjectFavorites()).toEqual([]);

    await writeObjectFavorites([3, 1, 3, -1, 0, 2.5]);

    expect(await readObjectFavorites()).toEqual([1, 3]);
  });
});

describe("discovery export", () => {
  it("exports a stable JSON payload with cached objects", async () => {
    await cacheObjects([stormBlade, water]);

    const blob = await exportDiscovery();
    const payload = JSON.parse(await blob.text()) as {
      version: number;
      exported_at: string;
      objects: GameObject[];
    };

    expect(blob.type).toBe("application/json");
    expect(payload.version).toBe(1);
    expect(new Date(payload.exported_at).toString()).not.toBe("Invalid Date");
    expect(payload.objects).toEqual([water, stormBlade]);
  });
});
