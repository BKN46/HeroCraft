import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "./api";

afterEach(() => {
  vi.restoreAllMocks();
});

describe("api client", () => {
  it("turns request timeouts into recoverable 408 errors", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((_input, init) =>
      new Promise((_resolve, reject) => {
        init?.signal?.addEventListener("abort", () => reject(new DOMException("Aborted", "AbortError")), { once: true });
      })
    );

    const request = api.craft([1, 2], "add", { suppressRecoverableError: true, timeoutMs: 5 });

    await expect(request).rejects.toEqual(expect.objectContaining({ status: 408 }));
  });

  it("preserves caller initiated aborts", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((_input, init) =>
      new Promise((_resolve, reject) => {
        init?.signal?.addEventListener("abort", () => reject(new DOMException("Aborted", "AbortError")), { once: true });
      })
    );
    const controller = new AbortController();

    const request = api.me({ signal: controller.signal, timeoutMs: 1_000 });
    controller.abort();

    await expect(request).rejects.toEqual(expect.objectContaining({ name: "AbortError" }));
  });

  it("posts account object reset", async () => {
    const responseBody = {
      user: {
        id: 1,
        login: "reset",
        nickname: "重置玩家",
        is_admin: false,
        is_banned: false,
        battle_chances: 5,
        sync_count_today: 0,
        sync_remaining_today: 5,
        stamina: 30,
        stamina_max: 30,
        stamina_refresh_at: "2026-07-04T00:00:00+08:00",
        permanent_stamina: 100,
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
        battle_chances: 5,
        sync_count_today: 0,
        sync_remaining_today: 5,
        stamina: 30,
        stamina_max: 30,
        stamina_refresh_at: "2026-07-04T00:00:00+08:00",
        permanent_stamina: 100,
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

  it("calls bounty endpoints and bounty temp craft payload", async () => {
    const object = {
      id: 9,
      name: "悬赏目标",
      emoji: "🎯",
      type: "item",
      source: "llm",
      is_banned: false,
      created_at: "2026-07-08T00:00:00Z",
      category_ids: []
    };
    const bounty = {
      id: 3,
      publisher_user_id: 1,
      publisher_nickname: "发布者",
      status: "active",
      target_names: ["悬赏目标"],
      reward_diamonds: 500,
      payout_diamonds: 400,
      claimer_user_id: null,
      claimer_nickname: null,
      claimed_object: null,
      matched_target_name: null,
      claimed_at: null,
      created_at: "2026-07-08T00:00:00Z",
      updated_at: "2026-07-08T00:00:00Z"
    };
    const status = {
      publish_limit: 1,
      published_today: 0,
      remaining_today: 1,
      temp_materials: [
        {
          id: 8,
          bounty_id: 3,
          object,
          remaining_uses: 3,
          total_uses: 3,
          status: "active",
          created_at: "2026-07-08T00:00:00Z",
          updated_at: "2026-07-08T00:00:00Z"
        }
      ]
    };
    const list = { items: [bounty], total: 1, limit: 20, offset: 0 };
    const mine = { published: list, completed: { items: [], total: 0, limit: 20, offset: 0 } };
    const fetchMock = vi.spyOn(globalThis, "fetch")
      .mockResolvedValueOnce({ ok: true, status: 200, json: async () => status } as Response)
      .mockResolvedValueOnce({ ok: true, status: 200, json: async () => list } as Response)
      .mockResolvedValueOnce({ ok: true, status: 200, json: async () => mine } as Response)
      .mockResolvedValueOnce({ ok: true, status: 200, json: async () => bounty } as Response)
      .mockResolvedValueOnce({ ok: true, status: 200, json: async () => ({ bounty, payout_diamonds: 400, diamonds: 900 }) } as Response)
      .mockResolvedValueOnce({ ok: true, status: 200, json: async () => ({ bounty: { ...bounty, status: "cancelled" }, diamonds: 1_400 }) } as Response)
      .mockResolvedValueOnce({ ok: true, status: 200, json: async () => ({ success: false, cached: true, new_discovery: false, first_discovery: false }) } as Response);

    await expect(api.bountyStatus()).resolves.toEqual(status);
    expect(fetchMock).toHaveBeenLastCalledWith("/api/bounties/status", expect.any(Object));
    await expect(api.bounties("?query=悬赏")).resolves.toEqual(list);
    expect(fetchMock).toHaveBeenLastCalledWith("/api/bounties?query=悬赏", expect.any(Object));
    await expect(api.myBounties()).resolves.toEqual(mine);
    await expect(api.createBounty(["悬赏目标"], 500)).resolves.toEqual(bounty);
    expect(fetchMock).toHaveBeenLastCalledWith(
      "/api/bounties",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({ target_names: ["悬赏目标"], reward_diamonds: 500 })
      })
    );
    await expect(api.submitBounty(3, 9)).resolves.toEqual({ bounty, payout_diamonds: 400, diamonds: 900 });
    expect(fetchMock).toHaveBeenLastCalledWith(
      "/api/bounties/3/submit",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({ object_id: 9 })
      })
    );
    await expect(api.cancelBounty(3)).resolves.toEqual({ bounty: { ...bounty, status: "cancelled" }, diamonds: 1_400 });
    expect(fetchMock).toHaveBeenLastCalledWith(
      "/api/bounties/3",
      expect.objectContaining({ method: "DELETE" })
    );
    await expect(api.plazaCraft([
      { object_id: 1, source: "owned" },
      { object_id: 9, source: "bounty_temp", bounty_temp_material_id: 8 }
    ])).resolves.toEqual({ success: false, cached: true, new_discovery: false, first_discovery: false });
    expect(fetchMock).toHaveBeenLastCalledWith(
      "/api/craft",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({
          ingredient_sources: [
            { object_id: 1, source: "owned" },
            { object_id: 9, source: "bounty_temp", bounty_temp_material_id: 8 }
          ],
          operation: "add"
        })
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
      scene_id: "casual",
      scene: { id: "casual", icon: "🎲", title: "休闲模式", description: "自由试阵", kind: "casual" },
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
      wish_points_awarded: 0,
      created_at: "2026-07-07T00:00:00Z"
    };
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => responseBody
    } as Response);

    await expect(api.friendBattle(2, "solo", "casual", "diamonds")).resolves.toEqual(responseBody);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/battles/friend",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({ friend_id: 2, mode: "solo", scene_id: "casual", payment_method: "diamonds" })
      })
    );
  });

  it("deletes a friend", async () => {
    const responseBody = { ok: true };
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => responseBody
    } as Response);

    await expect(api.deleteFriend(2)).resolves.toEqual(responseBody);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/friends/2",
      expect.objectContaining({
        method: "DELETE"
      })
    );
  });

  it("saves and deletes loadouts and starts battles with scene ids", async () => {
    const loadoutBody = {
      mode: "solo",
      scene_id: "pacific_1943",
      members: [{ character_id: 10, equipment_ids: [11] }],
      review_status: "approved",
      review_reason: "符合场景",
      updated_at: "2026-07-08T00:00:00Z"
    };
    const battleBody = {
      id: 13,
      mode: "solo",
      battle_type: "casual",
      scene_id: "pacific_1943",
      scene: { id: "pacific_1943", icon: "⚓", title: "1943年太平洋", description: "二战太平洋战场", kind: "strict" },
      background_pool: "现实",
      attacker_id: 1,
      attacker_nickname: "甲",
      defender_id: 2,
      defender_nickname: "乙",
      winner_user_id: 1,
      environment: "1943年太平洋",
      weather: "场景固定态势",
      summary: "挑战方获胜。",
      attacker_elo_before: null,
      attacker_elo_after: null,
      defender_elo_before: null,
      defender_elo_after: null,
      llm_raw_response: "{}",
      llm_latency_ms: 10,
      attacker_snapshot: { mode: "solo", members: [] },
      defender_snapshot: { mode: "solo", members: [] },
      trophy: { status: "not_applicable", object: null, reason: null },
      wish_points_awarded: 1,
      created_at: "2026-07-08T00:00:00Z"
    };
    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValueOnce({ ok: true, status: 200, json: async () => loadoutBody } as Response)
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        json: async () => ({ mode: "solo", scene_id: "pacific_1943", deleted: true })
      } as Response)
      .mockResolvedValueOnce({ ok: true, status: 200, json: async () => battleBody } as Response);

    await expect(api.saveLoadout("solo", "pacific_1943", [{ character_id: 10, equipment_ids: [11] }])).resolves.toEqual(loadoutBody);
    await expect(api.deleteLoadout("solo", "pacific_1943")).resolves.toEqual({
      mode: "solo",
      scene_id: "pacific_1943",
      deleted: true
    });
    await expect(api.startBattle("solo", "pacific_1943")).resolves.toEqual(battleBody);
    expect(fetchMock).toHaveBeenNthCalledWith(
      1,
      "/api/loadouts/solo",
      expect.objectContaining({
        method: "PUT",
        body: JSON.stringify({ scene_id: "pacific_1943", members: [{ character_id: 10, equipment_ids: [11] }] })
      })
    );
    expect(fetchMock).toHaveBeenNthCalledWith(
      2,
      "/api/loadouts/solo/pacific_1943",
      expect.objectContaining({
        method: "DELETE"
      })
    );
    expect(fetchMock).toHaveBeenNthCalledWith(
      3,
      "/api/battles/match",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({ mode: "solo", scene_id: "pacific_1943" })
      })
    );
  });

  it("loads battle scenes and scene leaderboards", async () => {
    const scenesBody = [{ id: "casual", icon: "🎲", title: "休闲模式", description: "自由试阵", kind: "casual" }];
    const leaderboardBody = {
      scene: scenesBody[0],
      generated_at: "2026-07-08T00:00:00Z",
      entries: [{ rank: 1, user_id: 1, nickname: "玩家", wins: 3 }],
      current_player: { rank: 1, user_id: 1, nickname: "玩家", wins: 3 }
    };
    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValueOnce({ ok: true, status: 200, json: async () => scenesBody } as Response)
      .mockResolvedValueOnce({ ok: true, status: 200, json: async () => leaderboardBody } as Response);

    await expect(api.battleScenes()).resolves.toEqual(scenesBody);
    await expect(api.sceneLeaderboard("casual")).resolves.toEqual(leaderboardBody);
    expect(fetchMock).toHaveBeenNthCalledWith(1, "/api/battle-scenes", expect.any(Object));
    expect(fetchMock).toHaveBeenNthCalledWith(2, "/api/battle-scenes/casual/leaderboard", expect.any(Object));
  });

  it("starts and polls battle image generation", async () => {
    const responseBody = {
      image_generation: {
        status: "pending",
        has_image: false,
        image_version: 0,
        cost_diamonds: 500
      },
      diamonds: 500
    };
    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValueOnce({ ok: true, status: 202, json: async () => responseBody } as Response)
      .mockResolvedValueOnce({ ok: true, status: 200, json: async () => responseBody } as Response);

    await expect(api.generateBattleImage(7, "request-token-123456", "写实照片风格")).resolves.toEqual(responseBody);
    await expect(api.battleImageGeneration(7)).resolves.toEqual(responseBody);
    expect(fetchMock).toHaveBeenNthCalledWith(
      1,
      "/api/battles/7/image-generation",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({ request_token: "request-token-123456", style_prompt: "写实照片风格" })
      })
    );
    expect(fetchMock).toHaveBeenNthCalledWith(2, "/api/battles/7/image-generation", expect.any(Object));
  });

  it("manages player and admin custom battle scenes", async () => {
    const scene = {
      id: "custom-7",
      icon: "🌕",
      title: "月面采矿城",
      description: "低重力采矿城的氧气储备与工程车辆决定战局。",
      kind: "strict",
      source: "custom",
      creator_user_id: 1,
      creator_nickname: "玩家",
      heat: 3,
      revision: 1,
      status: "active",
      next_edit_at: "2026-07-17T00:00:00Z",
      description_edit_window_ends_at: "2026-07-11T00:00:00Z",
      in_description_edit_window: false,
      can_edit: false,
      can_restore: false,
      created_at: "2026-07-10T00:00:00Z",
      updated_at: "2026-07-10T00:00:00Z"
    };
    const mutation = { scene, diamonds: 5000 };
    const fetchMock = vi.spyOn(globalThis, "fetch")
      .mockResolvedValueOnce({ ok: true, status: 200, json: async () => [scene] } as Response)
      .mockResolvedValueOnce({ ok: true, status: 200, json: async () => mutation } as Response)
      .mockResolvedValueOnce({ ok: true, status: 200, json: async () => mutation } as Response)
      .mockResolvedValueOnce({ ok: true, status: 200, json: async () => mutation } as Response)
      .mockResolvedValueOnce({ ok: true, status: 200, json: async () => mutation } as Response)
      .mockResolvedValueOnce({ ok: true, status: 200, json: async () => [scene] } as Response)
      .mockResolvedValueOnce({ ok: true, status: 200, json: async () => scene } as Response);
    const payload = { icon: "🌕", title: "月面采矿城", description: "低重力采矿城的氧气储备与工程车辆决定战局。" };

    await api.myBattleScenes();
    await api.createCustomBattleScene(payload);
    await api.updateCustomBattleScene("custom-7", payload);
    await api.archiveCustomBattleScene("custom-7");
    await api.restoreCustomBattleScene("custom-7");
    await api.adminCustomBattleScenes();
    await api.adminSetCustomBattleSceneStatus(7, "admin_disabled", "测试下架");

    expect(fetchMock).toHaveBeenNthCalledWith(2, "/api/battle-scenes/custom", expect.objectContaining({ method: "POST", body: JSON.stringify(payload) }));
    expect(fetchMock).toHaveBeenNthCalledWith(3, "/api/battle-scenes/custom/custom-7", expect.objectContaining({ method: "PATCH" }));
    expect(fetchMock).toHaveBeenNthCalledWith(4, "/api/battle-scenes/custom/custom-7/archive", expect.objectContaining({ method: "POST" }));
    expect(fetchMock).toHaveBeenNthCalledWith(5, "/api/battle-scenes/custom/custom-7/restore", expect.objectContaining({ method: "POST" }));
    expect(fetchMock).toHaveBeenNthCalledWith(7, "/api/admin/battle-scenes/custom/7", expect.objectContaining({
      method: "PATCH",
      body: JSON.stringify({ status: "admin_disabled", reason: "测试下架" })
    }));
  });

  it("posts object storage wallet exchange", async () => {
    const responseBody = {
      target: "object_storage",
      amount: 1,
      cost_diamonds: 100,
      diamonds: 900,
      stamina: 30,
      stamina_max: 30,
      stamina_refresh_at: "2026-07-04T00:00:00+08:00",
      permanent_stamina: 100,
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

  it("reads and switches the admin LLM provider", async () => {
    const providerSettings = {
      active_provider: "deepseek",
      options: [
        { name: "deepseek", label: "DeepSeek", model: "deepseek-v4-flash", configured: true, available: true, request_parameters: {}, diamonds_per_million_tokens: 9000 },
        { name: "qwen", label: "自部署 Qwen", model: "qwen38", configured: true, available: true, request_parameters: {}, diamonds_per_million_tokens: 9000 },
        { name: "zhipu", label: "智谱 GLM", model: "glm-5.3-flash", configured: true, available: true, request_parameters: {}, diamonds_per_million_tokens: 9000 }
      ],
      updated_at: "2026-08-21T00:00:00Z"
    };
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => providerSettings
    } as Response);

    await expect(api.adminLlmProvider()).resolves.toEqual(providerSettings);
    expect(fetchMock).toHaveBeenLastCalledWith("/api/admin/llm-provider", expect.any(Object));

    await api.adminUpdateLlmProvider("qwen");
    expect(fetchMock).toHaveBeenLastCalledWith(
      "/api/admin/llm-provider",
      expect.objectContaining({
        method: "PATCH",
        body: JSON.stringify({ provider: "qwen" })
      })
    );

    await api.adminUpdateLlmProviderProfile("zhipu", {
      model: "glm-5.3-flash",
      request_parameters: { temperature: 0.4 },
      diamonds_per_million_tokens: 12000
    });
    expect(fetchMock).toHaveBeenLastCalledWith(
      "/api/admin/llm-provider/zhipu/profile",
      expect.objectContaining({
        method: "PATCH",
        body: JSON.stringify({
          model: "glm-5.3-flash",
          request_parameters: { temperature: 0.4 },
          diamonds_per_million_tokens: 12000
        })
      })
    );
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

  it("calls speedrun gameplay endpoints", async () => {
    const object = { id: 9, name: "科比·布莱恩特", emoji: "🏀", type: "creature", source: "llm", is_banned: false, created_at: "2026-07-03T00:00:00Z", category_ids: [] };
    const bootstrap = {
      max_steps: 200,
      initial_objects: [object],
      main_challenge: { object_id: 9, object, detail: null },
      leaderboard: { object, entries: [], current_player: null, total_challenge_count: 0, challenger_count: 0 }
    };
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => bootstrap
    } as Response);

    await expect(api.speedrunBootstrap()).resolves.toEqual(bootstrap);
    expect(fetchMock).toHaveBeenLastCalledWith("/api/speedruns/bootstrap", expect.any(Object));

    const craftResponse = {
      success: true,
      result: object,
      cached: false,
      new_discovery: true,
      first_discovery: false,
      step_token: "token",
      inventory_object_ids: [1, 2, 3, 4, 9],
      step: {
        step_index: 1,
        operation: "add",
        ingredient_a: object,
        ingredient_b: object,
        success: true,
        result: object,
        cached: false,
        new_discovery: true,
        first_discovery: false,
        step_token: "token",
        inventory_object_ids: [1, 2, 3, 4, 9]
      }
    };
    fetchMock.mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => craftResponse
    } as Response);
    await api.speedrunCraft({
      step_index: 1,
      inventory_object_ids: [1, 2, 3, 4],
      previous_step_token: null,
      ingredient_ids: [1, 2],
      operation: "add"
    });
    expect(fetchMock).toHaveBeenLastCalledWith(
      "/api/speedruns/craft",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({
          step_index: 1,
          inventory_object_ids: [1, 2, 3, 4],
          previous_step_token: null,
          ingredient_ids: [1, 2],
          operation: "add"
        })
      })
    );

    const submitResponse = {
      record: { id: 1, user_id: 2, nickname: "玩家", result_object: object, step_count: 1, challenge_count: 1, steps: [], created_at: "2026-07-03T00:00:00Z", updated_at: "2026-07-03T00:00:00Z" },
      improved: true,
      leaderboard: bootstrap.leaderboard
    };
    fetchMock.mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => submitResponse
    } as Response);
    await api.submitSpeedrun(9, ["token"]);
    expect(fetchMock).toHaveBeenLastCalledWith(
      "/api/speedruns/submit",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({ result_object_id: 9, steps: [{ token: "token" }] })
      })
    );

    await api.speedrunLeaderboard();
    expect(fetchMock).toHaveBeenLastCalledWith("/api/speedruns/leaderboard?limit=10", expect.any(Object));
  });

  it("calls admin speedrun main challenge endpoints", async () => {
    const response = { main_challenge: { object_id: 96449, object: null, detail: "缺失" } };
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => response
    } as Response);

    await expect(api.adminSpeedrunMainChallenge()).resolves.toEqual(response);
    expect(fetchMock).toHaveBeenLastCalledWith("/api/admin/speedruns/main-challenge", expect.any(Object));

    await api.adminUpdateSpeedrunMainChallenge(96449);
    expect(fetchMock).toHaveBeenLastCalledWith(
      "/api/admin/speedruns/main-challenge",
      expect.objectContaining({
        method: "PATCH",
        body: JSON.stringify({ object_id: 96449 })
      })
    );
  });
});
