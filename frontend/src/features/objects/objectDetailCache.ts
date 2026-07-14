import { api } from "../../api";
import { cacheObjectDetail, cacheRecipes, readCachedObjectDetail } from "../../db";
import type { GameObject, ObjectDetail } from "../../types";

const OBJECT_DETAIL_REQUEST_TIMEOUT_MS = 20_000;
const pendingDetails = new Map<string, Promise<ObjectDetail>>();

function detailKey(userId: number, objectId: number): string {
  return `${userId}:${objectId}`;
}

function withCurrentObject(detail: ObjectDetail, object: GameObject): ObjectDetail {
  return { ...detail, ...object, craft_sources: detail.craft_sources };
}

async function cacheDetailAndRecipes(userId: number, detail: ObjectDetail): Promise<void> {
  await Promise.all([
    cacheObjectDetail(userId, detail),
    cacheRecipes(
      detail.craft_sources.map((source) => ({
        operation: source.operation,
        ingredientIds: [source.ingredient_a.id, source.ingredient_b.id] as [number, number],
        success: true as const,
        result: detail
      }))
    )
  ]);
}

export function loadObjectDetail(userId: number, object: GameObject): Promise<ObjectDetail> {
  const key = detailKey(userId, object.id);
  let pending = pendingDetails.get(key);
  if (!pending) {
    pending = (async () => {
      try {
        const cached = await readCachedObjectDetail(userId, object.id);
        if (cached) return cached;
      } catch {
        // IndexedDB can be unavailable in private browsing; fall back to the API.
      }

      const response = await api.objectDetail(object.id, {
        suppressRecoverableError: true,
        timeoutMs: OBJECT_DETAIL_REQUEST_TIMEOUT_MS
      });
      try {
        await cacheDetailAndRecipes(userId, response);
      } catch {
        // Detail display should not depend on a successful local cache write.
      }
      return response;
    })().finally(() => {
      pendingDetails.delete(key);
    });
    pendingDetails.set(key, pending);
  }
  return pending.then((detail) => withCurrentObject(detail, object));
}
