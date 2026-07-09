import { describe, expect, it } from "vitest";
import { TOAST_AUTO_DISMISS_MS, fetchAllObjects, patchUser, shouldDismissNotification, upsertLoadoutRow } from "./gameStore";
import type { GameObject, Loadout, ObjectListResponse, User } from "./types";

function makeObject(id: number): GameObject {
  return {
    id,
    name: `对象${id}`,
    emoji: "✨",
    type: "item",
    is_banned: false,
    category_ids: [],
    created_at: "2026-06-30T00:00:00Z"
  };
}

function response(items: GameObject[], total: number, offset: number): ObjectListResponse {
  return {
    items,
    total,
    limit: 500,
    offset
  };
}

describe("fetchAllObjects", () => {
  it("loads every object across pages", async () => {
    const firstPage = Array.from({ length: 500 }, (_, index) => makeObject(index + 1));
    const secondPage = Array.from({ length: 9 }, (_, index) => makeObject(index + 501));
    const calls: string[] = [];

    const items = await fetchAllObjects(async (params) => {
      calls.push(params);
      return calls.length === 1 ? response(firstPage, 509, 0) : response(secondPage, 509, 500);
    });

    expect(items).toHaveLength(509);
    expect(items[items.length - 1]?.id).toBe(509);
    expect(calls).toEqual(["?limit=500&offset=0", "?limit=500&offset=500"]);
  });

  it("stops after the first page when total fits in one page", async () => {
    const calls: string[] = [];

    const items = await fetchAllObjects(async (params) => {
      calls.push(params);
      return response([makeObject(1), makeObject(2)], 2, 0);
    });

    expect(items.map((item) => item.id)).toEqual([1, 2]);
    expect(calls).toEqual(["?limit=500&offset=0"]);
  });

  it("does not return partial results after abort", async () => {
    const controller = new AbortController();
    const firstPage = Array.from({ length: 500 }, (_, index) => makeObject(index + 1));

    const items = await fetchAllObjects(
      async (_params) => {
        controller.abort();
        return response(firstPage, 509, 0);
      },
      { signal: controller.signal }
    );

    expect(items).toEqual([]);
  });
});

function makeUser(): User {
  return {
    id: 1,
    login: "player",
    nickname: "玩家",
    is_admin: false,
    is_banned: false,
    battle_chances: 2,
    sync_count_today: 0,
    sync_remaining_today: 3,
    stamina: 5,
    stamina_max: 30,
    stamina_next_recovery_at: "2026-07-01T12:00:00Z",
    stamina_reserve: 0,
    stamina_reserve_max: 60,
    stamina_reserve_next_recovery_at: null,
    diamonds: 1000,
    wish_points: 0,
    object_storage_count: 10,
    object_storage_limit: 2000,
    craft_category_inheritance_enabled: true,
    created_at: "2026-07-01T00:00:00Z"
  };
}

describe("patchUser", () => {
  it("updates wallet fields while keeping the rest of the user", () => {
    const user = makeUser();

    const patched = patchUser(user, {
      diamonds: 900,
      stamina: 6,
      battle_chances: 3
    });

    expect(patched).toMatchObject({
      id: user.id,
      login: user.login,
      diamonds: 900,
      stamina: 6,
      battle_chances: 3,
      stamina_max: 30
    });
  });

  it("does nothing when no user is logged in", () => {
    expect(patchUser(null, { diamonds: 900 })).toBeNull();
  });
});

function makeLoadout(scene_id: string, character_id: number): Loadout {
  return {
    mode: "solo",
    scene_id,
    members: [{ character_id, equipment_ids: [] }],
    review_status: scene_id === "casual" ? "not_required" : "approved",
    review_reason: null,
    updated_at: "2026-07-08T00:00:00Z"
  };
}

describe("upsertLoadoutRow", () => {
  it("keys loadouts by scene and mode", () => {
    const casual = makeLoadout("casual", 1);
    const strict = makeLoadout("pacific_1943", 2);
    const updatedStrict = makeLoadout("pacific_1943", 3);

    const rows = upsertLoadoutRow(upsertLoadoutRow([casual], strict), updatedStrict);

    expect(rows).toHaveLength(2);
    expect(rows.find((item) => item.scene_id === "casual")?.members[0]?.character_id).toBe(1);
    expect(rows.find((item) => item.scene_id === "pacific_1943")?.members[0]?.character_id).toBe(3);
  });
});

describe("toast notification helpers", () => {
  it("keeps toast auto-dismiss at five seconds", () => {
    expect(TOAST_AUTO_DISMISS_MS).toBe(5000);
  });

  it("only dismisses the notification that created the timeout", () => {
    expect(shouldDismissNotification({ id: 1, message: "旧提示" }, 1)).toBe(true);
    expect(shouldDismissNotification({ id: 2, message: "新提示" }, 1)).toBe(false);
    expect(shouldDismissNotification(null, 1)).toBe(false);
  });
});
