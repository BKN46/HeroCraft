import type { BattleMode, GameObject, LoadoutMember, ObjectCategory, ObjectGroupPreference, ObjectType } from "./types";

export type CategoryTabId = "all" | "first_craft" | "none" | `category:${number}`;
export type ObjectCategoryFilter = number | "all" | "none" | "first_craft";
export type LegacyObjectType = ObjectType | "character";
export type LegacyGameObject = Omit<
  GameObject,
  "type" | "category_ids" | "is_banned" | "ban_reason" | "banned_at" | "banned_by_user_id" | "discovery_method" | "is_first_discoverer"
> & {
  type: LegacyObjectType;
  category_ids?: number[];
  is_banned?: boolean;
  ban_reason?: string | null;
  banned_at?: string | null;
  banned_by_user_id?: number | null;
  discovery_method?: string | null;
  is_first_discoverer?: boolean;
};
export type ObjectSortMode = "emoji" | "obtained_asc" | "obtained_desc" | "dictionary" | "category" | "custom";
export type ObjectBackgroundFilter = "all" | "none" | "现实" | "历史" | "幻想" | "神话";
export type ObjectFilterOptions = {
  currentUserId?: number | null;
};
export type ObjectDisplayItem =
  | { kind: "object"; object: GameObject; grouped: false }
  | { kind: "object"; object: GameObject; grouped: true; groupId: string }
  | { kind: "group"; group: ObjectGroupPreference; objects: GameObject[]; representative: GameObject; expanded: boolean };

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
    discovery_method: object.discovery_method ?? null,
    is_first_discoverer: Boolean(object.is_first_discoverer),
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

export function isFirstCraftObject(object: GameObject, currentUserId?: number | null): boolean {
  return Boolean(object.is_first_discoverer) || (currentUserId != null && object.first_discoverer_id === currentUserId);
}

export function categoryTabIdForCategory(categoryId: number): CategoryTabId {
  return `category:${categoryId}`;
}

export function categoryFilterToTabId(filter: ObjectCategoryFilter): CategoryTabId {
  if (filter === "all" || filter === "none" || filter === "first_craft") return filter;
  return categoryTabIdForCategory(filter);
}

export function categoryTabIdToFilter(tabId: CategoryTabId): ObjectCategoryFilter {
  if (tabId === "all" || tabId === "none" || tabId === "first_craft") return tabId;
  return Number(tabId.slice("category:".length));
}

export function defaultCategoryTabOrder(categories: ObjectCategory[]): CategoryTabId[] {
  return ["all", ...categories.map((category) => categoryTabIdForCategory(category.id)), "first_craft", "none"];
}

export function normalizeCategoryTabOrder(storedOrder: string[], categories: ObjectCategory[]): CategoryTabId[] {
  const defaults = defaultCategoryTabOrder(categories);
  const defaultSet = new Set<string>(defaults);
  const seen = new Set<string>();
  const result: CategoryTabId[] = [];
  for (const tabId of storedOrder) {
    if (!defaultSet.has(tabId) || seen.has(tabId)) continue;
    seen.add(tabId);
    result.push(tabId as CategoryTabId);
  }
  for (const tabId of defaults) {
    if (!seen.has(tabId)) {
      seen.add(tabId);
      result.push(tabId);
    }
  }
  return result;
}

export function normalizeObjectOrder(storedOrder: number[], objects: GameObject[]): number[] {
  const objectIds = new Set(objects.map((object) => object.id));
  const seen = new Set<number>();
  const result: number[] = [];
  for (const objectId of storedOrder) {
    if (!objectIds.has(objectId) || seen.has(objectId)) continue;
    seen.add(objectId);
    result.push(objectId);
  }
  for (const object of objects) {
    if (!seen.has(object.id)) {
      seen.add(object.id);
      result.push(object.id);
    }
  }
  return result;
}

export function reorderVisibleObjectOrder(globalOrder: number[], visibleIds: number[], draggedId: number, targetId: number): number[] {
  const completeOrder = [...globalOrder];
  const knownIds = new Set(completeOrder);
  for (const id of visibleIds) {
    if (!knownIds.has(id)) {
      knownIds.add(id);
      completeOrder.push(id);
    }
  }
  if (draggedId === targetId) return completeOrder;
  const visibleSet = new Set(visibleIds);
  const orderedVisible = normalizeVisibleOrder(completeOrder, visibleIds).filter((id) => id !== draggedId);
  const targetIndex = orderedVisible.indexOf(targetId);
  if (targetIndex < 0 || !visibleSet.has(draggedId)) return completeOrder;
  orderedVisible.splice(targetIndex, 0, draggedId);
  let cursor = 0;
  const remainingVisible = new Set(visibleIds);
  return completeOrder.map((id) => {
    if (!remainingVisible.has(id)) return id;
    const replacement = orderedVisible[cursor] ?? id;
    cursor += 1;
    return replacement;
  });
}

export function normalizeObjectGroups(groups: ObjectGroupPreference[], objects: GameObject[]): ObjectGroupPreference[] {
  const objectIds = new Set(objects.map((object) => object.id));
  const assignedIds = new Set<number>();
  const seenGroupIds = new Set<string>();
  const result: ObjectGroupPreference[] = [];
  for (const group of groups) {
    const groupId = String(group.id || "").trim();
    if (!groupId || seenGroupIds.has(groupId)) continue;
    const nextIds: number[] = [];
    for (const objectId of group.object_ids) {
      if (!objectIds.has(objectId) || assignedIds.has(objectId) || nextIds.includes(objectId)) continue;
      nextIds.push(objectId);
    }
    if (nextIds.length < 2) continue;
    nextIds.forEach((objectId) => assignedIds.add(objectId));
    seenGroupIds.add(groupId);
    result.push({ id: groupId, object_ids: nextIds });
  }
  return result;
}

export function createObjectGroup(
  groups: ObjectGroupPreference[],
  selectedIds: number[],
  visibleOrder: number[],
  objects: GameObject[],
  groupId: string
): ObjectGroupPreference[] {
  const selectedSet = new Set(selectedIds);
  const orderedIds = [
    ...visibleOrder.filter((id) => selectedSet.has(id)),
    ...selectedIds.filter((id) => !visibleOrder.includes(id))
  ];
  const replacement = { id: groupId, object_ids: orderedIds };
  return normalizeObjectGroups(
    [...groups.map((group) => ({ ...group, object_ids: group.object_ids.filter((id) => !selectedSet.has(id)) })), replacement],
    objects
  );
}

export function ungroupObjects(
  groups: ObjectGroupPreference[],
  selectedIds: number[],
  objects: GameObject[]
): ObjectGroupPreference[] {
  const selectedSet = new Set(selectedIds);
  return normalizeObjectGroups(
    groups.map((group) => ({ ...group, object_ids: group.object_ids.filter((id) => !selectedSet.has(id)) })),
    objects
  );
}

export function toggleVisibleSelection(current: ReadonlySet<number>, visibleIds: number[]): Set<number> {
  const next = new Set(current);
  const allSelected = visibleIds.length > 0 && visibleIds.every((id) => next.has(id));
  for (const id of visibleIds) {
    if (allSelected) {
      next.delete(id);
    } else {
      next.add(id);
    }
  }
  return next;
}

export function objectDisplayItems(
  objects: GameObject[],
  groups: ObjectGroupPreference[],
  expandedGroupIds: ReadonlySet<string>
): ObjectDisplayItem[] {
  const groupByObjectId = new Map<number, ObjectGroupPreference>();
  for (const group of groups) {
    for (const objectId of group.object_ids) {
      groupByObjectId.set(objectId, group);
    }
  }
  const visibleObjectsByGroupId = new Map<string, GameObject[]>();
  for (const object of objects) {
    const group = groupByObjectId.get(object.id);
    if (!group) continue;
    const visibleObjects = visibleObjectsByGroupId.get(group.id) ?? [];
    visibleObjects.push(object);
    visibleObjectsByGroupId.set(group.id, visibleObjects);
  }
  const emittedGroups = new Set<string>();
  const items: ObjectDisplayItem[] = [];
  for (const object of objects) {
    const group = groupByObjectId.get(object.id);
    if (!group) {
      items.push({ kind: "object", object, grouped: false });
      continue;
    }
    if (emittedGroups.has(group.id)) continue;
    const visibleObjects = visibleObjectsByGroupId.get(group.id) ?? [];
    if (visibleObjects.length < 2) {
      items.push({ kind: "object", object, grouped: false });
      continue;
    }
    emittedGroups.add(group.id);
    const expanded = expandedGroupIds.has(group.id);
    items.push({ kind: "group", group, objects: visibleObjects, representative: visibleObjects[0], expanded });
    if (expanded) {
      for (const member of visibleObjects) {
        items.push({ kind: "object", object: member, grouped: true, groupId: group.id });
      }
    }
  }
  return items;
}

function normalizeVisibleOrder(globalOrder: number[], visibleIds: number[]): number[] {
  const visibleSet = new Set(visibleIds);
  const seen = new Set<number>();
  const result: number[] = [];
  for (const id of globalOrder) {
    if (!visibleSet.has(id) || seen.has(id)) continue;
    seen.add(id);
    result.push(id);
  }
  for (const id of visibleIds) {
    if (!seen.has(id)) {
      seen.add(id);
      result.push(id);
    }
  }
  return result;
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
  favoriteIds?: ReadonlySet<number>,
  options: {
    categoryTabOrder?: CategoryTabId[];
    customObjectOrder?: number[];
  } = {}
): T[] {
  const customRank = new Map((options.customObjectOrder ?? []).map((id, index) => [id, index]));
  const categoryRank = new Map(
    (options.categoryTabOrder ?? [])
      .filter((tabId): tabId is `category:${number}` => tabId.startsWith("category:"))
      .map((tabId, index) => [Number(tabId.slice("category:".length)), index])
  );

  function customCompare(left: GameObject, right: GameObject): number {
    return (customRank.get(left.id) ?? Number.MAX_SAFE_INTEGER) - (customRank.get(right.id) ?? Number.MAX_SAFE_INTEGER);
  }

  function categoryCompare(left: GameObject, right: GameObject): number {
    const uncategorizedRank = Number.MAX_SAFE_INTEGER - 1;
    const leftRank = Math.min(...left.category_ids.map((id) => categoryRank.get(id) ?? Number.MAX_SAFE_INTEGER), uncategorizedRank);
    const rightRank = Math.min(...right.category_ids.map((id) => categoryRank.get(id) ?? Number.MAX_SAFE_INTEGER), uncategorizedRank);
    if (leftRank !== rightRank) return leftRank - rightRank;
    return customCompare(left, right) || compareObjectsByObtained(left, right, "asc");
  }

  return [...objects].sort((left, right) => {
    const leftFavorite = favoriteIds?.has(left.id) ? 1 : 0;
    const rightFavorite = favoriteIds?.has(right.id) ? 1 : 0;
    if (leftFavorite !== rightFavorite) return rightFavorite - leftFavorite;
    if (mode === "custom") return customCompare(left, right) || compareObjectsByObtained(left, right, "asc");
    if (mode === "category") return categoryCompare(left, right);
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
  categoryFilter: ObjectCategoryFilter = "all",
  options: ObjectFilterOptions = {}
): GameObject[] {
  const term = query.trim().toLocaleLowerCase();
  return objects.filter((object) => {
    const matchesType = typeFilter === "all" || object.type === typeFilter;
    const matchesCategory =
      categoryFilter === "all" ||
      (categoryFilter === "none"
        ? object.category_ids.length === 0
        : categoryFilter === "first_craft"
          ? isFirstCraftObject(object, options.currentUserId)
          : object.category_ids.includes(categoryFilter));
    const matchesQuery = !term || object.name.toLocaleLowerCase().includes(term);
    return matchesType && matchesCategory && matchesQuery;
  });
}

export function autoCategoryCost(evaluatedCount: number): number {
  return Math.max(1, Math.floor(Math.max(0, evaluatedCount) / 1000)) * 1000;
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
