import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "./api";

afterEach(() => {
  vi.restoreAllMocks();
});

describe("api client", () => {
  it("posts account object reset", async () => {
    const responseBody = {
      user: {
        id: 1,
        login: "reset",
        nickname: "重置玩家",
        is_admin: false,
        is_banned: false,
        solo_elo: 1000,
        team_elo: 1000,
        elo_ratings: {
          solo: { "现实": 1000, "历史": 1000, "幻想": 1000 },
          team: { "现实": 1000, "历史": 1000, "幻想": 1000 }
        },
        battle_chances: 5,
        sync_count_today: 0,
        sync_remaining_today: 5,
        stamina: 30,
        stamina_max: 30,
        stamina_next_recovery_at: null,
        stamina_reserve: 0,
        stamina_reserve_max: 60,
        stamina_reserve_next_recovery_at: null,
        diamonds: 0,
        wish_points: 0,
        object_storage_count: 4,
        object_storage_limit: 2000,
        craft_category_inheritance_enabled: true,
        created_at: "2026-07-03T00:00:00Z",
        last_login_at: null
      }
    };
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => responseBody
    } as Response);

    await expect(api.resetObjects()).resolves.toEqual(responseBody);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/auth/reset-objects",
      expect.objectContaining({
        method: "POST"
      })
    );
  });

  it("patches profile nickname and game preferences", async () => {
    const responseBody = {
      user: {
        id: 1,
        login: "profile",
        nickname: "新昵称",
        is_admin: false,
        is_banned: false,
        solo_elo: 1000,
        team_elo: 1000,
        elo_ratings: {
          solo: { "现实": 1000, "历史": 1000, "幻想": 1000 },
          team: { "现实": 1000, "历史": 1000, "幻想": 1000 }
        },
        battle_chances: 5,
        sync_count_today: 0,
        sync_remaining_today: 5,
        stamina: 30,
        stamina_max: 30,
        stamina_next_recovery_at: null,
        stamina_reserve: 0,
        stamina_reserve_max: 60,
        stamina_reserve_next_recovery_at: null,
        diamonds: 0,
        wish_points: 0,
        object_storage_count: 4,
        object_storage_limit: 2000,
        craft_category_inheritance_enabled: false,
        created_at: "2026-07-03T00:00:00Z",
        last_login_at: null
      }
    };
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => responseBody
    } as Response);

    await expect(api.updateProfile("新昵称")).resolves.toEqual(responseBody);
    expect(fetchMock).toHaveBeenLastCalledWith(
      "/api/auth/profile",
      expect.objectContaining({
        method: "PATCH",
        body: JSON.stringify({ nickname: "新昵称" })
      })
    );

    await expect(api.updateProfile({ craft_category_inheritance_enabled: false })).resolves.toEqual(responseBody);
    expect(fetchMock).toHaveBeenLastCalledWith(
      "/api/auth/profile",
      expect.objectContaining({
        method: "PATCH",
        body: JSON.stringify({ craft_category_inheritance_enabled: false })
      })
    );
  });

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

  it("posts wish lamp payload", async () => {
    const responseBody = {
      object: {
        id: 99,
        name: "龙形便签夹",
        emoji: "🪔",
        type: "item",
        description: "看起来像龙，实际只能夹便签。",
        source: "llm",
        is_banned: false,
        created_at: "2026-07-07T00:00:00Z",
        category_ids: []
      },
      cost_wish_points: 200,
      wish_points: 0,
      first_discovery: true,
      twist_note: "字面给了龙形，实际只是便签夹。"
    };
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => responseBody
    } as Response);

    await expect(api.wish("龙")).resolves.toEqual(responseBody);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/wishing-lamp/wish",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({ wish: "龙" })
      })
    );
  });

  it("posts friend battle payment method", async () => {
    const responseBody = {
      id: 12,
      mode: "solo",
      battle_type: "friend",
      payment_method: "diamonds",
      diamond_cost: 124,
      llm_total_tokens: 12345,
      background_pool: "现实",
      attacker_id: 1,
      attacker_nickname: "好友甲",
      defender_id: 2,
      defender_nickname: "好友乙",
      winner_user_id: 1,
      environment: "测试战场",
      weather: "晴朗",
      summary: "挑战方获胜。",
      attacker_elo_before: null,
      attacker_elo_after: null,
      defender_elo_before: null,
      defender_elo_after: null,
      llm_raw_response: "{}",
      llm_latency_ms: 12,
      attacker_snapshot: { mode: "solo", members: [] },
      defender_snapshot: { mode: "solo", members: [] },
      trophy: { status: "not_applicable", object: null, reason: null },
      created_at: "2026-07-07T00:00:00Z"
    };
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => responseBody
    } as Response);

    await expect(api.friendBattle(2, "solo", "diamonds")).resolves.toEqual(responseBody);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/battles/friend",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({ friend_id: 2, mode: "solo", payment_method: "diamonds" })
      })
    );
  });

  it("posts object storage wallet exchange", async () => {
    const responseBody = {
      target: "object_storage",
      amount: 1,
      cost_diamonds: 100,
      diamonds: 900,
      stamina: 30,
      stamina_max: 30,
      stamina_next_recovery_at: null,
      stamina_reserve: 0,
      stamina_reserve_max: 60,
      stamina_reserve_next_recovery_at: null,
      battle_chances: 5,
      object_storage_count: 2000,
      object_storage_limit: 2100,
      plaza_craft_daily_limit: 3,
      plaza_craft_used_today: 0,
      plaza_craft_remaining_today: 3,
      plaza_craft_purchased_today: 0,
      plaza_craft_next_cost: 1000
    };
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => responseBody
    } as Response);

    await expect(api.exchangeWallet("object_storage", 1)).resolves.toEqual(responseBody);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/wallet/exchange",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({ target: "object_storage", amount: 1 })
      })
    );
  });

  it("calls admin overview and player operations", async () => {
    const overview = {
      registered_player_count: 10,
      active_player_24h_count: 3,
      object_count: 40,
      recipe_count: 20
    };
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => overview
    } as Response);

    await expect(api.adminOverview()).resolves.toEqual(overview);
    expect(fetchMock).toHaveBeenCalledWith("/api/admin/overview", expect.any(Object));

    fetchMock.mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({ player: { id: 1, nickname: "新昵称" } })
    } as Response);

    await api.adminSetPlayerBan(1, true, "测试封禁");
    expect(fetchMock).toHaveBeenLastCalledWith(
      "/api/admin/players/1/ban",
      expect.objectContaining({
        method: "PATCH",
        body: JSON.stringify({ is_banned: true, note: "测试封禁" })
      })
    );

    await api.adminUpdatePlayerNickname(1, "新昵称");
    expect(fetchMock).toHaveBeenLastCalledWith(
      "/api/admin/players/1/nickname",
      expect.objectContaining({
        method: "PATCH",
        body: JSON.stringify({ nickname: "新昵称" })
      })
    );

    await api.adminGrantPlayerObject(1, 99, "补发彩蛋");
    expect(fetchMock).toHaveBeenLastCalledWith(
      "/api/admin/players/1/objects",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({ object_id: 99, note: "补发彩蛋" })
      })
    );

    await api.adminAddPlayerWishPoints(1, 200, "神灯补偿");
    expect(fetchMock).toHaveBeenLastCalledWith(
      "/api/admin/players/1/wish-points",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({ amount: 200, note: "神灯补偿" })
      })
    );

    const craftPath = {
      target: { id: 9, name: "蒸汽", emoji: "♨️", type: "element", source: "llm", is_banned: false, created_at: "2026-07-03T00:00:00Z", category_ids: [] },
      reachable: true,
      elapsed_ms: 1.25,
      tree_step_count: 1,
      unique_step_count: 1,
      scanned_recipe_count: 20,
      base_object_ids: [1, 2, 3, 4],
      steps: [],
      tree: null
    };
    fetchMock.mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => craftPath
    } as Response);

    await expect(api.adminCraftPath(9)).resolves.toEqual(craftPath);
    expect(fetchMock).toHaveBeenLastCalledWith("/api/admin/objects/9/craft-path", expect.any(Object));
  });

  it("calls admin recipe creation and manual updates", async () => {
    const recipe = {
      id: 3,
      operation: "add",
      ingredient_a: { id: 1, name: "水", emoji: "💧", type: "element", source: "system", is_banned: false, created_at: "2026-07-03T00:00:00Z", category_ids: [] },
      ingredient_b: { id: 2, name: "火", emoji: "🔥", type: "element", source: "system", is_banned: false, created_at: "2026-07-03T00:00:00Z", category_ids: [] },
      result: { id: 9, name: "蒸汽", emoji: "♨️", type: "element", source: "llm", is_banned: false, created_at: "2026-07-03T00:00:00Z", category_ids: [] },
      failed: false,
      created_at: "2026-07-03T00:00:00Z",
      updated_at: "2026-07-03T00:00:00Z"
    };
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => recipe
    } as Response);

    await api.adminCreateRecipe({
      operation: "add",
      ingredient_a_id: 1,
      ingredient_b_id: 2,
      result_object_id: 9,
      failed: false,
      failure_reason: null
    });
    expect(fetchMock).toHaveBeenLastCalledWith(
      "/api/admin/recipes",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({
          operation: "add",
          ingredient_a_id: 1,
          ingredient_b_id: 2,
          result_object_id: 9,
          failed: false,
          failure_reason: null
        })
      })
    );

    await api.adminUpdateRecipe(3, { failed: true, failure_reason: "管理员手动标记失败" });
    expect(fetchMock).toHaveBeenLastCalledWith(
      "/api/admin/recipes/3",
      expect.objectContaining({
        method: "PATCH",
        body: JSON.stringify({ failed: true, failure_reason: "管理员手动标记失败" })
      })
    );

    fetchMock.mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({ recipe, first_discovery: false })
    } as Response);
    await api.adminRegenerateRecipe(3);
    expect(fetchMock).toHaveBeenLastCalledWith(
      "/api/admin/recipes/3/regenerate",
      expect.objectContaining({ method: "POST" })
    );
  });

  it("calls admin object search and full object update", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({ items: [], total: 0, limit: 20, offset: 0 })
    } as Response);

    await api.adminObjects("?q=水");
    expect(fetchMock).toHaveBeenCalledWith("/api/admin/objects?q=水", expect.any(Object));

    const payload = {
      name: "剑",
      emoji: "🗡️",
      type: "equipment" as const,
      description: "测试装备",
      background: "历史",
      specialty: "锋利",
      weakness: "易锈",
      is_banned: false,
      ban_reason: null
    };
    fetchMock.mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({ id: 9, ...payload, created_at: "2026-07-03T00:00:00Z", category_ids: [] })
    } as Response);

    await api.adminUpdateObject(9, payload);
    expect(fetchMock).toHaveBeenLastCalledWith(
      "/api/admin/objects/9",
      expect.objectContaining({
        method: "PATCH",
        body: JSON.stringify(payload)
      })
    );
  });
});
