import { describe, expect, it } from "vitest";
import {
  expectedLoadoutMembers,
  filterObjectsForDailyContest,
  filterObjects,
  inferDailyContestPrefilter,
  isLoadoutValid,
  loadoutValidationMessage,
  normalizeGameObject,
  sortObjects,
  sortObjectsByEmoji
} from "./gameRules";
import type { GameObject, LoadoutMember } from "./types";

function makeObject(
  object: Omit<GameObject, "category_ids" | "is_banned" | "ban_reason" | "banned_at" | "banned_by_user_id"> &
    Partial<Pick<GameObject, "is_banned" | "ban_reason" | "banned_at" | "banned_by_user_id">> & {
      category_ids?: number[];
    }
): GameObject {
  return { category_ids: [], is_banned: false, ...object };
}

const objects: GameObject[] = [
  makeObject({
    id: 1,
    name: "水",
    emoji: "💧",
    type: "element",
    created_at: "2026-06-30T00:00:00Z",
    discovered_at: "2026-06-30T00:02:00Z"
  }),
  makeObject({
    id: 2,
    name: "Storm Blade",
    emoji: "🗡️",
    type: "equipment",
    category_ids: [10, 20],
    created_at: "2026-06-30T00:00:00Z",
    discovered_at: "2026-06-30T00:04:00Z"
  }),
  makeObject({
    id: 3,
    name: "人",
    emoji: "🧍",
    type: "creature",
    category_ids: [20],
    created_at: "2026-06-30T00:00:00Z",
    discovered_at: "2026-06-30T00:03:00Z"
  }),
  makeObject({
    id: 4,
    name: "猫",
    emoji: "🐱",
    type: "creature",
    created_at: "2026-06-30T00:00:00Z",
    discovered_at: "2026-06-30T00:01:00Z"
  }),
  makeObject({
    id: 5,
    name: "生命",
    emoji: "🧬",
    type: "concept",
    category_ids: [10],
    created_at: "2026-06-30T00:00:00Z",
    discovered_at: "2026-06-30T00:05:00Z"
  })
];

describe("filterObjects", () => {
  it("filters by type", () => {
    expect(filterObjects(objects, "", "equipment").map((item) => item.id)).toEqual([2]);
    expect(filterObjects(objects, "", "concept").map((item) => item.id)).toEqual([5]);
  });

  it("filters by trimmed case-insensitive name query", () => {
    expect(filterObjects(objects, " storm ", "all").map((item) => item.id)).toEqual([2]);
  });

  it("combines query and type filters", () => {
    expect(filterObjects(objects, "人", "creature").map((item) => item.id)).toEqual([3]);
    expect(filterObjects(objects, "人", "equipment")).toEqual([]);
  });

  it("filters by custom category and uncategorized objects", () => {
    expect(filterObjects(objects, "", "all", 10).map((item) => item.id)).toEqual([2, 5]);
    expect(filterObjects(objects, "", "all", 20).map((item) => item.id)).toEqual([2, 3]);
    expect(filterObjects(objects, "", "all", "none").map((item) => item.id)).toEqual([1, 4]);
  });

  it("combines query, type, and custom category filters", () => {
    expect(filterObjects(objects, "storm", "equipment", 20).map((item) => item.id)).toEqual([2]);
    expect(filterObjects(objects, "storm", "equipment", 10).map((item) => item.id)).toEqual([2]);
    expect(filterObjects(objects, "storm", "equipment", "none")).toEqual([]);
  });
});

describe("daily contest object prefilter", () => {
  const dailyObjects: GameObject[] = [
    makeObject({ id: 21, name: "猫", emoji: "🐱", type: "creature", background: "现实", created_at: "2026-06-30T00:00:00Z" }),
    makeObject({ id: 22, name: "鬼", emoji: "👻", type: "creature", background: "幻想", created_at: "2026-06-30T00:00:00Z" }),
    makeObject({ id: 23, name: "盘古", emoji: "🌍", type: "creature", background: "神话", created_at: "2026-06-30T00:00:00Z" }),
    makeObject({ id: 24, name: "速度", emoji: "💨", type: "concept", created_at: "2026-06-30T00:00:00Z" }),
    makeObject({ id: 25, name: "自行车", emoji: "🚲", type: "item", background: "现实", created_at: "2026-06-30T00:00:00Z" })
  ];

  it("infers type and mythic exclusion from contest wording", () => {
    expect(inferDailyContestPrefilter("吃得最多的非神话生物").type).toBe("creature");
    expect(inferDailyContestPrefilter("吃得最多的非神话生物").excludeMythic).toBe(true);
    expect(inferDailyContestPrefilter("最让人摸不着头脑的概念").type).toBe("concept");
    expect(inferDailyContestPrefilter("最适合奔跑的非生物").type).toBe("all");
    expect(inferDailyContestPrefilter("最适合奔跑的非生物").excludedTypes).toEqual(["creature"]);
    expect(inferDailyContestPrefilter("最安全的日常用品，必须是人类制造的物品").type).toBe("item");
  });

  it("filters by inferred and manual daily contest filters", () => {
    expect(filterObjectsForDailyContest(dailyObjects, "", "creature", "all", true).map((item) => item.id)).toEqual([21, 22]);
    expect(filterObjectsForDailyContest(dailyObjects, "", "all", "all", false, ["creature"]).map((item) => item.id)).toEqual([24, 25]);
    expect(filterObjectsForDailyContest(dailyObjects, "", "item", "all", false, ["creature"]).map((item) => item.id)).toEqual([25]);
    expect(filterObjectsForDailyContest(dailyObjects, "", "all", "现实", false).map((item) => item.id)).toEqual([21, 25]);
    expect(filterObjectsForDailyContest(dailyObjects, "车", "all", "all", false).map((item) => item.id)).toEqual([25]);
  });

  it("excludes banned objects from daily contest candidates", () => {
    const banned = { ...dailyObjects[1], is_banned: true, ban_reason: "测试封禁" };

    expect(filterObjectsForDailyContest([dailyObjects[0], banned], "", "all", "all", false).map((item) => item.id)).toEqual([21]);
  });
});

describe("object normalization and sorting", () => {
  it("normalizes legacy character objects to creatures", () => {
    expect(normalizeGameObject({ ...objects[2], type: "character" }).type).toBe("creature");
  });

  it("normalizes legacy ban fields with safe defaults", () => {
    const normalized = normalizeGameObject({
      id: 99,
      name: "旧对象",
      emoji: "✨",
      type: "item",
      created_at: "2026-06-30T00:00:00Z"
    });

    expect(normalized.is_banned).toBe(false);
    expect(normalized.ban_reason).toBeNull();
  });

  it("sorts by favorite first then emoji, name, and id", () => {
    const favoriteIds = new Set([1]);
    const sorted = sortObjectsByEmoji([objects[2], objects[0], objects[1], objects[3]], favoriteIds);

    expect(sorted.map((item) => item.id)).toEqual([1, 4, 2, 3]);
  });

  it("sorts by obtained order in both directions", () => {
    const shuffled = [objects[2], objects[0], objects[1], objects[3]];

    expect(sortObjects(shuffled, "obtained_asc").map((item) => item.id)).toEqual([4, 1, 3, 2]);
    expect(sortObjects(shuffled, "obtained_desc").map((item) => item.id)).toEqual([2, 3, 1, 4]);
  });

  it("sorts by dictionary order", () => {
    const names: GameObject[] = [
      makeObject({ id: 10, name: "Beta", emoji: "✨", type: "item", created_at: "2026-06-30T00:00:00Z" }),
      makeObject({ id: 11, name: "Alpha", emoji: "🔥", type: "item", created_at: "2026-06-30T00:00:00Z" }),
      makeObject({ id: 12, name: "Alpha 2", emoji: "🌊", type: "item", created_at: "2026-06-30T00:00:00Z" })
    ];

    expect(sortObjects(names, "dictionary").map((item) => item.name)).toEqual(["Alpha", "Alpha 2", "Beta"]);
  });

  it("keeps favorites first for non-emoji sort modes", () => {
    const favoriteIds = new Set([2]);

    expect(sortObjects(objects, "obtained_asc", favoriteIds).map((item) => item.id)).toEqual([2, 4, 1, 3, 5]);
  });
});

describe("loadout rules", () => {
  const solo: LoadoutMember[] = [{ character_id: 3, equipment_ids: [2] }];
  const validTeam: LoadoutMember[] = [
    { character_id: 3, equipment_ids: [] },
    { character_id: 4, equipment_ids: [2] },
    { character_id: 5, equipment_ids: [2, 6] }
  ];

  it("knows expected member counts", () => {
    expect(expectedLoadoutMembers("solo")).toBe(1);
    expect(expectedLoadoutMembers("team")).toBe(3);
  });

  it("validates solo loadouts", () => {
    expect(isLoadoutValid("solo", solo)).toBe(true);
    expect(isLoadoutValid("solo", [{ character_id: 0, equipment_ids: [] }])).toBe(false);
    expect(loadoutValidationMessage("solo")).toBe("请选择出战生物");
  });

  it("rejects banned objects in loadouts when object data is available", () => {
    const bannedEquipment = objects.map((object) => (object.id === 2 ? { ...object, is_banned: true, ban_reason: "测试封禁" } : object));

    expect(isLoadoutValid("solo", solo, bannedEquipment)).toBe(false);
    expect(loadoutValidationMessage("solo", solo, bannedEquipment)).toBe("Storm Blade 已被封禁，无法装备");
  });

  it("validates team loadouts require three different creatures", () => {
    expect(isLoadoutValid("team", validTeam)).toBe(true);
    expect(isLoadoutValid("team", validTeam.slice(0, 2))).toBe(false);
    expect(
      isLoadoutValid("team", [
        { character_id: 3, equipment_ids: [] },
        { character_id: 3, equipment_ids: [] },
        { character_id: 5, equipment_ids: [] }
      ])
    ).toBe(false);
    expect(loadoutValidationMessage("team")).toBe("小队需要 3 个不同生物");
  });
});
