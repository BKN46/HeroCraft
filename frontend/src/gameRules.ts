import type { BattleMode, GameObject, LoadoutMember, ObjectType } from "./types";

export type LegacyObjectType = ObjectType | "character";
export type LegacyGameObject = Omit<GameObject, "type" | "category_ids" | "is_banned" | "ban_reason" | "banned_at" | "banned_by_user_id"> & {
  type: LegacyObjectType;
  category_ids?: number[];
  is_banned?: boolean;
  ban_reason?: string | null;
  banned_at?: string | null;
  banned_by_user_id?: number | null;
};
export type ObjectSortMode = "emoji" | "obtained_asc" | "obtained_desc" | "dictionary";
export type ObjectBackgroundFilter = "all" | "none" | "现实" | "历史" | "幻想" | "神话";

export interface DailyContestPrefilter {
  type: ObjectType | "all";
  excludedTypes: ObjectType[];
  background: ObjectBackgroundFilter;
  excludeMythic: boolean;
}

const DEFAULT_DAILY_CONTEST_PREFILTER: DailyContestPrefilter = {
  type: "all",
  excludedTypes: [],
  background: "all",
  excludeMythic: false
};

function compareStrings(left: string, right: string): number {
  if (left < right) return -1;
  if (left > right) return 1;
  return 0;
}

export function normalizeGameObject(object: LegacyGameObject): GameObject {
  return {
    ...object,
    type: object.type === "character" ? "creature" : object.type,
    is_banned: Boolean(object.is_banned),
    ban_reason: object.ban_reason ?? null,
    banned_at: object.banned_at ?? null,
    banned_by_user_id: object.banned_by_user_id ?? null,
    category_ids: Array.isArray(object.category_ids)
      ? Array.from(new Set(object.category_ids.filter((id) => Number.isInteger(id) && id > 0)))
      : []
  };
}

export function isObjectUsable(object: GameObject | null | undefined): boolean {
  return Boolean(object && !object.is_banned);
}

export function objectBanLabel(object: GameObject | null | undefined): string {
  if (!object?.is_banned) return "";
  return object.ban_reason ? `已封禁：${object.ban_reason}` : "已封禁";
}

export function compareObjectsByEmoji(left: GameObject, right: GameObject): number {
  return compareStrings(left.emoji, right.emoji) || compareStrings(left.name, right.name) || left.id - right.id;
}

export function compareObjectsByDictionary(left: GameObject, right: GameObject): number {
  return left.name.localeCompare(right.name, "zh-Hans-CN", { numeric: true }) || compareObjectsByEmoji(left, right);
}

function compareObjectsByObtained(left: GameObject, right: GameObject, direction: "asc" | "desc"): number {
  const leftTime = left.discovered_at ? Date.parse(left.discovered_at) : Number.NaN;
  const rightTime = right.discovered_at ? Date.parse(right.discovered_at) : Number.NaN;
  const leftValue = Number.isNaN(leftTime) ? left.id : leftTime;
  const rightValue = Number.isNaN(rightTime) ? right.id : rightTime;
  const ordered = leftValue - rightValue || left.id - right.id;
  return direction === "asc" ? ordered : -ordered;
}

export function compareObjectsBySortMode(left: GameObject, right: GameObject, mode: ObjectSortMode): number {
  if (mode === "obtained_asc") return compareObjectsByObtained(left, right, "asc");
  if (mode === "obtained_desc") return compareObjectsByObtained(left, right, "desc");
  if (mode === "dictionary") return compareObjectsByDictionary(left, right);
  return compareObjectsByEmoji(left, right);
}

export function sortObjects<T extends GameObject>(
  objects: T[],
  mode: ObjectSortMode = "emoji",
  favoriteIds?: ReadonlySet<number>
): T[] {
  return [...objects].sort((left, right) => {
    const leftFavorite = favoriteIds?.has(left.id) ? 1 : 0;
    const rightFavorite = favoriteIds?.has(right.id) ? 1 : 0;
    if (leftFavorite !== rightFavorite) return rightFavorite - leftFavorite;
    return compareObjectsBySortMode(left, right, mode);
  });
}

export function sortObjectsByEmoji<T extends GameObject>(objects: T[], favoriteIds?: ReadonlySet<number>): T[] {
  return sortObjects(objects, "emoji", favoriteIds);
}

export function filterObjects(
  objects: GameObject[],
  query: string,
  typeFilter: ObjectType | "all",
  categoryFilter: number | "all" | "none" = "all"
): GameObject[] {
  const term = query.trim().toLocaleLowerCase();
  return objects.filter((object) => {
    const matchesType = typeFilter === "all" || object.type === typeFilter;
    const matchesCategory =
      categoryFilter === "all" ||
      (categoryFilter === "none" ? object.category_ids.length === 0 : object.category_ids.includes(categoryFilter));
    const matchesQuery = !term || object.name.toLocaleLowerCase().includes(term);
    return matchesType && matchesCategory && matchesQuery;
  });
}

export function inferDailyContestPrefilter(themeText: string): DailyContestPrefilter {
  const text = themeText.replace(/\s+/g, "");
  const result: DailyContestPrefilter = { ...DEFAULT_DAILY_CONTEST_PREFILTER };
  if (!text) return result;

  if (/(非生物|不是生物|不能是生物|排除生物|不含生物|不要生物|禁止生物|非角色|不是角色|不能是角色|非人物|不是人物)/.test(text)) {
    result.excludedTypes = ["creature"];
  }

  if (!result.excludedTypes.includes("creature") && /(生物|角色|人物|动物|怪物|职业|非神话生物)/.test(text)) result.type = "creature";
  else if (/(装备|武器|护甲)/.test(text)) result.type = "equipment";
  else if (/(概念|关系|制度|状态|主题|意义)/.test(text)) result.type = "concept";
  else if (/(元素|物质|力量|自然力)/.test(text)) result.type = "element";
  else if (/(物品|物件|用品|器物|道具|工具|东西|人造|人类制造|日常用品)/.test(text)) result.type = "item";

  if (/(非神话|不是神话|不能是神话|排除神话|不含神话)/.test(text)) result.excludeMythic = true;
  if (/(现实逻辑|现实背景|现实对象|现实中|真实世界)/.test(text)) result.background = "现实";
  else if (/(历史背景|历史记载|历史人物|历史对象)/.test(text)) result.background = "历史";
  else if (/(幻想背景|幻想作品|奇幻|虚构作品)/.test(text)) result.background = "幻想";
  else if (/(神话背景|神话传统|神话对象|宗教)/.test(text) && !result.excludeMythic) result.background = "神话";

  return result;
}

export function filterObjectsForDailyContest(
  objects: GameObject[],
  query: string,
  typeFilter: ObjectType | "all",
  backgroundFilter: ObjectBackgroundFilter,
  excludeMythic: boolean,
  excludedTypes: ObjectType[] = []
): GameObject[] {
  const term = query.trim().toLocaleLowerCase();
  return objects.filter((object) => {
    if (object.is_banned) return false;
    if (typeFilter !== "all" && object.type !== typeFilter) return false;
    if (excludedTypes.includes(object.type)) return false;
    if (excludeMythic && object.background === "神话") return false;
    if (backgroundFilter !== "all" && object.background !== backgroundFilter) return false;
    return !term || object.name.toLocaleLowerCase().includes(term);
  });
}

export function expectedLoadoutMembers(mode: BattleMode): number {
  return mode === "solo" ? 1 : 3;
}

export function isLoadoutValid(mode: BattleMode, members: LoadoutMember[], objects: GameObject[] = []): boolean {
  const expected = expectedLoadoutMembers(mode);
  const selected = members.map((member) => member.character_id).filter(Boolean);
  if (members.length !== expected || selected.length !== expected) return false;
  if (mode === "team" && new Set(selected).size !== expected) return false;
  if (objects.length) {
    const objectById = new Map(objects.map((object) => [object.id, object]));
    for (const member of members) {
      const character = objectById.get(member.character_id);
      if (character?.is_banned) return false;
      for (const equipmentId of member.equipment_ids) {
        if (objectById.get(equipmentId)?.is_banned) return false;
      }
    }
  }
  return true;
}

export function loadoutValidationMessage(mode: BattleMode, members: LoadoutMember[] = [], objects: GameObject[] = []): string {
  if (objects.length) {
    const objectById = new Map(objects.map((object) => [object.id, object]));
    for (const member of members) {
      const character = objectById.get(member.character_id);
      if (character?.is_banned) return `${character.name} 已被封禁，无法出战`;
      const bannedEquipment = member.equipment_ids.map((id) => objectById.get(id)).find((object) => object?.is_banned);
      if (bannedEquipment) return `${bannedEquipment.name} 已被封禁，无法装备`;
    }
  }
  return mode === "solo" ? "请选择出战生物" : "小队需要 3 个不同生物";
}
