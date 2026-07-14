import type { CraftOperation, CraftSource, GameObject, ObjectDetail } from "./types";
import { normalizeGameObject, sortObjectsByEmoji, type LegacyGameObject } from "./gameRules";

const DB_NAME = "herocraft";
const DB_VERSION = 5;
const OBJECT_STORE = "objects";
const META_STORE = "meta";
const RECIPE_STORE = "recipes";
const OBJECT_DETAIL_STORE = "objectDetails";
const OBJECT_FAVORITES_KEY = "object_favorites_v1";
const DEFAULT_CACHE_CHUNK_SIZE = 500;

type CacheObjectsOptions = {
  chunkSize?: number;
};

export type CachedRecipe =
  | {
      key: string;
      operation: CraftOperation;
      ingredient_a_id: number;
      ingredient_b_id: number;
      success: true;
      result: GameObject;
      failure_reason?: null;
      updated_at: string;
    }
  | {
      key: string;
      operation: CraftOperation;
      ingredient_a_id: number;
      ingredient_b_id: number;
      success: false;
      result?: null;
      failure_reason: string;
      updated_at: string;
    };

export type RecipeCacheInput =
  | {
      operation: CraftOperation;
      ingredientIds: [number, number];
      success: true;
      result: GameObject;
    }
  | {
      operation: CraftOperation;
      ingredientIds: [number, number];
      success: false;
      failure_reason: string;
    };

type CachedObjectDetail = ObjectDetail & {
  cache_key: string;
  user_id: number;
  object_id: number;
  cached_at: string;
};

function objectDetailCacheKey(userId: number, objectId: number): string {
  return `${userId}:${objectId}`;
}

function normalizeCraftSource(source: CraftSource): CraftSource {
  return {
    ...source,
    ingredient_a: normalizeGameObject(source.ingredient_a),
    ingredient_b: normalizeGameObject(source.ingredient_b)
  };
}

function normalizeObjectDetail(detail: ObjectDetail): ObjectDetail {
  return {
    ...normalizeGameObject(detail),
    craft_sources: detail.craft_sources.map(normalizeCraftSource)
  };
}

export function localRecipeKey(operation: CraftOperation, firstId: number, secondId: number): string {
  const [left, right] = operation === "add" ? [Math.min(firstId, secondId), Math.max(firstId, secondId)] : [firstId, secondId];
  return `${operation}:${left}:${right}`;
}

function normalizeRecipeInput(input: RecipeCacheInput): CachedRecipe {
  const [left, right] =
    input.operation === "add"
      ? [Math.min(input.ingredientIds[0], input.ingredientIds[1]), Math.max(input.ingredientIds[0], input.ingredientIds[1])]
      : input.ingredientIds;
  const base = {
    key: localRecipeKey(input.operation, input.ingredientIds[0], input.ingredientIds[1]),
    operation: input.operation,
    ingredient_a_id: left,
    ingredient_b_id: right,
    updated_at: new Date().toISOString()
  };
  if (input.success) {
    return { ...base, success: true, result: normalizeGameObject(input.result), failure_reason: null };
  }
  return { ...base, success: false, failure_reason: input.failure_reason };
}

function ensureObjectIndexes(store: IDBObjectStore): void {
  if (!store.indexNames.contains("type")) {
    store.createIndex("type", "type", { unique: false });
  }
  if (!store.indexNames.contains("name")) {
    store.createIndex("name", "name", { unique: false });
  }
  if (!store.indexNames.contains("type_name")) {
    store.createIndex("type_name", ["type", "name"], { unique: false });
  }
}

function waitForTransaction(tx: IDBTransaction): Promise<void> {
  return new Promise((resolve, reject) => {
    tx.oncomplete = () => resolve();
    tx.onerror = () => reject(tx.error);
    tx.onabort = () => reject(tx.error);
  });
}

function yieldToEventLoop(): Promise<void> {
  return new Promise((resolve) => globalThis.setTimeout(resolve, 0));
}

async function writeSchemaMetadata(db: IDBDatabase): Promise<void> {
  const tx = db.transaction([META_STORE], "readwrite");
  tx.objectStore(META_STORE).put({ key: "client_schema_version", value: DB_VERSION });
  await waitForTransaction(tx);
}

function openDb(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(DB_NAME, DB_VERSION);
    let settled = false;
    request.onupgradeneeded = () => {
      const db = request.result;
      if (!db.objectStoreNames.contains(OBJECT_STORE)) {
        const store = db.createObjectStore(OBJECT_STORE, { keyPath: "id" });
        ensureObjectIndexes(store);
      } else {
        const tx = request.transaction;
        if (tx) ensureObjectIndexes(tx.objectStore(OBJECT_STORE));
      }
      if (!db.objectStoreNames.contains(META_STORE)) {
        db.createObjectStore(META_STORE, { keyPath: "key" });
      }
      if (!db.objectStoreNames.contains(RECIPE_STORE)) {
        const recipeStore = db.createObjectStore(RECIPE_STORE, { keyPath: "key" });
        recipeStore.createIndex("operation", "operation", { unique: false });
        recipeStore.createIndex("ingredient_a_id", "ingredient_a_id", { unique: false });
        recipeStore.createIndex("ingredient_b_id", "ingredient_b_id", { unique: false });
      }
      if (!db.objectStoreNames.contains(OBJECT_DETAIL_STORE)) {
        const detailStore = db.createObjectStore(OBJECT_DETAIL_STORE, { keyPath: "cache_key" });
        detailStore.createIndex("user_id", "user_id", { unique: false });
        detailStore.createIndex("object_id", "object_id", { unique: false });
      }
    };
    request.onsuccess = () => {
      const db = request.result;
      if (settled) {
        db.close();
        return;
      }
      db.onversionchange = () => db.close();
      writeSchemaMetadata(db)
        .then(() => {
          settled = true;
          resolve(db);
        })
        .catch((error) => {
          db.close();
          settled = true;
          reject(error);
        });
    };
    request.onerror = () => {
      if (settled) return;
      settled = true;
      reject(request.error);
    };
    request.onblocked = () => {
      if (settled) return;
      settled = true;
      reject(new Error("IndexedDB upgrade is blocked by another HeroCraft tab"));
    };
  });
}

export async function cacheObjects(objects: GameObject[], options: CacheObjectsOptions = {}): Promise<void> {
  const normalized = sortObjectsByEmoji(objects.map(normalizeGameObject));
  if (!normalized.length) return;
  const chunkSize = Math.max(1, Math.floor(options.chunkSize ?? DEFAULT_CACHE_CHUNK_SIZE));
  const db = await openDb();
  try {
    for (let start = 0; start < normalized.length; start += chunkSize) {
      const tx = db.transaction([OBJECT_STORE], "readwrite");
      const store = tx.objectStore(OBJECT_STORE);
      normalized.slice(start, start + chunkSize).forEach((object) => store.put(object));
      await waitForTransaction(tx);
      if (start + chunkSize < normalized.length) await yieldToEventLoop();
    }
  } finally {
    db.close();
  }
}

export async function replaceCachedObjects(objects: GameObject[], options: CacheObjectsOptions = {}): Promise<void> {
  const normalized = sortObjectsByEmoji(objects.map(normalizeGameObject));
  const chunkSize = Math.max(1, Math.floor(options.chunkSize ?? DEFAULT_CACHE_CHUNK_SIZE));
  const db = await openDb();
  try {
    const clearTx = db.transaction([OBJECT_STORE], "readwrite");
    clearTx.objectStore(OBJECT_STORE).clear();
    await waitForTransaction(clearTx);
    for (let start = 0; start < normalized.length; start += chunkSize) {
      const tx = db.transaction([OBJECT_STORE], "readwrite");
      const store = tx.objectStore(OBJECT_STORE);
      normalized.slice(start, start + chunkSize).forEach((object) => store.put(object));
      await waitForTransaction(tx);
      if (start + chunkSize < normalized.length) await yieldToEventLoop();
    }
  } finally {
    db.close();
  }
}

export async function listCachedObjects(): Promise<GameObject[]> {
  const db = await openDb();
  const result = await new Promise<GameObject[]>((resolve, reject) => {
    const tx = db.transaction([OBJECT_STORE], "readonly");
    const request = tx.objectStore(OBJECT_STORE).getAll();
    request.onsuccess = () => resolve((request.result as LegacyGameObject[]).map(normalizeGameObject));
    request.onerror = () => reject(request.error);
  });
  db.close();
  return sortObjectsByEmoji(result);
}

export async function deleteCachedObject(objectId: number): Promise<void> {
  const db = await openDb();
  try {
    const tx = db.transaction([OBJECT_STORE], "readwrite");
    tx.objectStore(OBJECT_STORE).delete(objectId);
    await waitForTransaction(tx);
  } finally {
    db.close();
  }
}

export async function writeMeta(key: string, value: unknown): Promise<void> {
  const db = await openDb();
  await new Promise<void>((resolve, reject) => {
    const tx = db.transaction([META_STORE], "readwrite");
    tx.objectStore(META_STORE).put({ key, value });
    tx.oncomplete = () => resolve();
    tx.onerror = () => reject(tx.error);
  });
  db.close();
}

export async function readMeta<T>(key: string): Promise<T | null> {
  const db = await openDb();
  const result = await new Promise<T | null>((resolve, reject) => {
    const tx = db.transaction([META_STORE], "readonly");
    const request = tx.objectStore(META_STORE).get(key);
    request.onsuccess = () => {
      const row = request.result as { key: string; value: T } | undefined;
      resolve(row?.value ?? null);
    };
    request.onerror = () => reject(request.error);
  });
  db.close();
  return result;
}

export async function readObjectFavorites(): Promise<number[]> {
  const value = await readMeta<unknown>(OBJECT_FAVORITES_KEY);
  if (!Array.isArray(value)) return [];
  return Array.from(new Set(value.filter((item): item is number => Number.isInteger(item) && item > 0)));
}

export async function writeObjectFavorites(ids: number[]): Promise<void> {
  const value = Array.from(new Set(ids.filter((id) => Number.isInteger(id) && id > 0))).sort((a, b) => a - b);
  await writeMeta(OBJECT_FAVORITES_KEY, value);
}

export async function cacheRecipe(input: RecipeCacheInput): Promise<void> {
  const db = await openDb();
  try {
    const tx = db.transaction([RECIPE_STORE], "readwrite");
    tx.objectStore(RECIPE_STORE).put(normalizeRecipeInput(input));
    await waitForTransaction(tx);
  } finally {
    db.close();
  }
}

export async function cacheRecipes(inputs: RecipeCacheInput[]): Promise<void> {
  if (!inputs.length) return;
  const db = await openDb();
  try {
    const tx = db.transaction([RECIPE_STORE], "readwrite");
    const store = tx.objectStore(RECIPE_STORE);
    inputs.forEach((input) => store.put(normalizeRecipeInput(input)));
    await waitForTransaction(tx);
  } finally {
    db.close();
  }
}

export async function readCachedRecipe(
  operation: CraftOperation,
  firstId: number,
  secondId: number
): Promise<CachedRecipe | null> {
  const db = await openDb();
  try {
    return await new Promise<CachedRecipe | null>((resolve, reject) => {
      const tx = db.transaction([RECIPE_STORE], "readonly");
      const request = tx.objectStore(RECIPE_STORE).get(localRecipeKey(operation, firstId, secondId));
      request.onsuccess = () => {
        const row = request.result as CachedRecipe | undefined;
        if (!row) {
          resolve(null);
          return;
        }
        if (row.success) {
          resolve({ ...row, result: normalizeGameObject(row.result) });
        } else {
          resolve(row);
        }
      };
      request.onerror = () => reject(request.error);
    });
  } finally {
    db.close();
  }
}

export async function cacheObjectDetail(userId: number, detail: ObjectDetail): Promise<void> {
  const normalized = normalizeObjectDetail(detail);
  const row: CachedObjectDetail = {
    ...normalized,
    cache_key: objectDetailCacheKey(userId, normalized.id),
    user_id: userId,
    object_id: normalized.id,
    cached_at: new Date().toISOString()
  };
  const db = await openDb();
  try {
    const tx = db.transaction([OBJECT_DETAIL_STORE], "readwrite");
    tx.objectStore(OBJECT_DETAIL_STORE).put(row);
    await waitForTransaction(tx);
  } finally {
    db.close();
  }
}

export async function readCachedObjectDetail(userId: number, objectId: number): Promise<ObjectDetail | null> {
  const db = await openDb();
  try {
    const row = await new Promise<CachedObjectDetail | null>((resolve, reject) => {
      const tx = db.transaction([OBJECT_DETAIL_STORE], "readonly");
      const request = tx.objectStore(OBJECT_DETAIL_STORE).get(objectDetailCacheKey(userId, objectId));
      request.onsuccess = () => resolve((request.result as CachedObjectDetail | undefined) ?? null);
      request.onerror = () => reject(request.error);
    });
    if (!row) return null;
    const { cache_key: _cacheKey, user_id: _userId, object_id: _objectId, cached_at: _cachedAt, ...detail } = row;
    return normalizeObjectDetail(detail);
  } finally {
    db.close();
  }
}

export async function addCachedObjectCraftSource(
  userId: number,
  result: GameObject,
  source: CraftSource
): Promise<void> {
  const cached = await readCachedObjectDetail(userId, result.id);
  if (!cached) return;
  const normalizedSource = normalizeCraftSource(source);
  const sourceKey = localRecipeKey(
    normalizedSource.operation,
    normalizedSource.ingredient_a.id,
    normalizedSource.ingredient_b.id
  );
  const sources = cached.craft_sources.some(
    (item) => localRecipeKey(item.operation, item.ingredient_a.id, item.ingredient_b.id) === sourceKey
  )
    ? cached.craft_sources
    : [...cached.craft_sources, normalizedSource];
  await cacheObjectDetail(userId, { ...cached, ...normalizeGameObject(result), craft_sources: sources });
}

export async function exportDiscovery(): Promise<Blob> {
  const objects = await listCachedObjects();
  return new Blob(
    [
      JSON.stringify(
        {
          version: 1,
          exported_at: new Date().toISOString(),
          objects
        },
        null,
        2
      )
    ],
    { type: "application/json" }
  );
}
