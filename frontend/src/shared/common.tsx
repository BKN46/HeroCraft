import { LoaderCircle } from "lucide-react";
import { useEffect, useState } from "react";
import { ApiError } from "../api";
import { cacheRecipes } from "../db";
import type { ObjectBackgroundFilter, ObjectSortMode } from "../gameRules";
import type { CraftOperation, GameObject, ObjectDetail as ObjectDetailData, ObjectType } from "../types";

export type Tab = "craft" | "speedrun" | "plaza" | "bounties" | "lamp" | "loadouts" | "battle" | "daily" | "social" | "messages" | "redeem" | "account" | "admin";
export type ObjectViewMode = "standard" | "compact";
export type CraftSlotSource =
  | { kind: "owned" }
  | { kind: "plaza"; displayId: number; ownerNickname: string }
  | { kind: "bounty_temp"; tempMaterialId: number; remainingUses?: number };
export type CraftSlotItem = { object: GameObject; source: CraftSlotSource };
export type { ObjectCategoryFilter } from "../gameRules";

export function swapCraftSlots(
  slots: [CraftSlotItem | null, CraftSlotItem | null]
): [CraftSlotItem | null, CraftSlotItem | null] {
  return [slots[1], slots[0]];
}

export const typeLabels: Record<ObjectType, string> = {
  element: "元素",
  item: "物品",
  equipment: "装备",
  creature: "生物",
  concept: "概念"
};
export const dailyBackgroundFilters: Array<{ value: ObjectBackgroundFilter; label: string }> = [
  { value: "all", label: "全部背景" },
  { value: "none", label: "无背景" },
  { value: "现实", label: "现实" },
  { value: "历史", label: "历史" },
  { value: "幻想", label: "幻想" },
  { value: "神话", label: "神话" }
];

export const typeFilterTabs: Array<{ value: ObjectType | "all"; label: string }> = [
  { value: "all", label: "全部" },
  ...Object.entries(typeLabels).map(([value, label]) => ({ value: value as ObjectType, label }))
];
export const objectSortOptions: Array<{ value: ObjectSortMode; label: string }> = [
  { value: "emoji", label: "按照 emoji 排序" },
  { value: "obtained_asc", label: "获得顺序正序" },
  { value: "obtained_desc", label: "获得顺序倒序" },
  { value: "dictionary", label: "字典序" },
  { value: "category", label: "按分类排序" },
  { value: "custom", label: "自定义顺序" }
];
export const objectViewModeOptions: Array<{ value: ObjectViewMode; label: string }> = [
  { value: "standard", label: "普通" },
  { value: "compact", label: "方格" }
];
export const PROTECTED_INITIAL_OBJECT_NAMES = new Set(["水", "火", "土", "风"]);
export const STANDARD_OBJECT_CARD_HEIGHT = 76;
export const STANDARD_OBJECT_GRID_MIN_WIDTH = 160;
export const COMPACT_OBJECT_CARD_HEIGHT = 72;
export const COMPACT_OBJECT_GRID_MIN_WIDTH = 72;
export const OBJECT_GRID_GAP = 10;
export const VIRTUAL_LIST_THRESHOLD = 80;
export const SEARCH_DEBOUNCE_MS = 140;
export const ADMIN_PAGE_SIZE = 20;
export const OBJECT_SORT_STORAGE_KEY = "herocraft_object_sort_mode_v1";
export const OBJECT_VIEW_MODE_STORAGE_KEY = "herocraft_object_view_mode_v1";
export const CATEGORY_TAB_ORDER_STORAGE_KEY = "herocraft_category_tab_order_v1";
export const OBJECT_CUSTOM_ORDER_STORAGE_KEY = "herocraft_object_custom_order_v1";
export const OBJECT_GROUPS_STORAGE_KEY = "herocraft_object_groups_v1";
export const MOBILE_OBJECT_CARD_SCALE_STORAGE_KEY = "herocraft_mobile_object_card_scale_v2";
export const DESKTOP_OBJECT_CARD_SCALE_STORAGE_KEY = "herocraft_desktop_object_card_scale_v2";
export const DETAIL_PANE_WIDTH_STORAGE_KEY = "herocraft_detail_pane_width_v1";
export const FEATURE_PANE_WIDTH_STORAGE_KEY = "herocraft_feature_pane_width_v1";
export const DEFAULT_OBJECT_SORT_MODE: ObjectSortMode = "obtained_asc";
export const DEFAULT_OBJECT_VIEW_MODE: ObjectViewMode = "standard";
export const DEFAULT_OBJECT_CARD_SCALE = 1;
export const MIN_OBJECT_CARD_SCALE = 0.7;
export const MAX_OBJECT_CARD_SCALE = 1.5;
export const LONG_PRESS_DETAIL_MS = 500;
export const LONG_PRESS_MOVE_TOLERANCE = 10;
export const DEFAULT_DETAIL_PANE_WIDTH = 380;
export const DEFAULT_FEATURE_PANE_WIDTH = 640;
export const MIN_DETAIL_PANE_WIDTH = 300;
export const MIN_FEATURE_PANE_WIDTH = 360;
export const MAX_DETAIL_PANE_WIDTH = 760;

export function clamp(value: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, value));
}

export function isObjectSortMode(value: unknown): value is ObjectSortMode {
  return (
    value === "emoji" ||
    value === "obtained_asc" ||
    value === "obtained_desc" ||
    value === "dictionary" ||
    value === "category" ||
    value === "custom"
  );
}

export function initialObjectSortMode(): ObjectSortMode {
  if (typeof window === "undefined") return DEFAULT_OBJECT_SORT_MODE;
  try {
    const stored = window.localStorage.getItem(OBJECT_SORT_STORAGE_KEY);
    return isObjectSortMode(stored) ? stored : DEFAULT_OBJECT_SORT_MODE;
  } catch {
    return DEFAULT_OBJECT_SORT_MODE;
  }
}

export function isObjectViewMode(value: unknown): value is ObjectViewMode {
  return value === "standard" || value === "compact";
}

export function initialObjectViewMode(): ObjectViewMode {
  if (typeof window === "undefined") return DEFAULT_OBJECT_VIEW_MODE;
  try {
    const stored = window.localStorage.getItem(OBJECT_VIEW_MODE_STORAGE_KEY);
    return isObjectViewMode(stored) ? stored : DEFAULT_OBJECT_VIEW_MODE;
  } catch {
    return DEFAULT_OBJECT_VIEW_MODE;
  }
}

export function initialStoredWidth(storageKey: string, fallback: number, min: number): number {
  if (typeof window === "undefined") return fallback;
  try {
    const rawValue = window.localStorage.getItem(storageKey);
    if (rawValue === null || rawValue.trim() === "") return fallback;
    const stored = Number(rawValue);
    return Number.isFinite(stored) ? clamp(stored, min, MAX_DETAIL_PANE_WIDTH) : fallback;
  } catch {
    return fallback;
  }
}

export function initialStoredScale(storageKey: string): number {
  if (typeof window === "undefined") return DEFAULT_OBJECT_CARD_SCALE;
  try {
    const rawValue = window.localStorage.getItem(storageKey);
    if (rawValue === null || rawValue.trim() === "") return DEFAULT_OBJECT_CARD_SCALE;
    const stored = Number(rawValue);
    return Number.isFinite(stored) ? clamp(stored, MIN_OBJECT_CARD_SCALE, MAX_OBJECT_CARD_SCALE) : DEFAULT_OBJECT_CARD_SCALE;
  } catch {
    return DEFAULT_OBJECT_CARD_SCALE;
  }
}

export function errorText(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  if (error instanceof Error) return error.message;
  return "操作失败";
}

const utc8DateTimeFormatter = new Intl.DateTimeFormat("zh-CN", {
  timeZone: "Asia/Shanghai",
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23"
});

function parseBackendDate(value: string | Date): Date {
  if (value instanceof Date) return value;
  const hasTimeZone = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(value);
  return new Date(hasTimeZone ? value : `${value}Z`);
}

export function formatUtc8DateTime(value?: string | Date | null): string {
  if (!value) return "未记录";
  const date = parseBackendDate(value);
  if (Number.isNaN(date.getTime())) return "未记录";
  const parts = utc8DateTimeFormatter.formatToParts(date).reduce<Record<string, string>>((acc, part) => {
    if (part.type !== "literal") acc[part.type] = part.value;
    return acc;
  }, {});
  return `${parts.year}-${parts.month}-${parts.day} ${parts.hour}:${parts.minute}`;
}

export function objectTitle(object?: GameObject | null): string {
  return object ? `${object.emoji} ${object.name}` : "空";
}

export function slotObject(slot?: CraftSlotItem | null): GameObject | null {
  return slot?.object ?? null;
}

export function slotTitle(slot?: CraftSlotItem | null): string {
  if (!slot) return "空";
  const suffix =
    slot.source.kind === "plaza"
      ? " · 广场"
      : slot.source.kind === "bounty_temp"
        ? ` · 临时${slot.source.remainingUses != null ? ` ${slot.source.remainingUses}` : ""}`
        : "";
  return `${slot.object.emoji} ${slot.object.name}${suffix}`;
}

export function ownedSlot(object: GameObject): CraftSlotItem {
  return { object, source: { kind: "owned" } };
}

export function craftOperationSymbol(operation: CraftOperation = "add"): string {
  return operation === "subtract" ? "−" : "+";
}

export function craftOperationLabel(operation: CraftOperation = "add"): string {
  return operation === "subtract" ? "减法合成" : "加法合成";
}

export const pinyinInitialBoundaries: Array<[string, string]> = [
  ["A", "阿"],
  ["B", "八"],
  ["C", "擦"],
  ["D", "搭"],
  ["E", "蛾"],
  ["F", "发"],
  ["G", "噶"],
  ["H", "哈"],
  ["J", "击"],
  ["K", "咔"],
  ["L", "垃"],
  ["M", "妈"],
  ["N", "拿"],
  ["O", "哦"],
  ["P", "啪"],
  ["Q", "七"],
  ["R", "然"],
  ["S", "撒"],
  ["T", "他"],
  ["W", "挖"],
  ["X", "西"],
  ["Y", "压"],
  ["Z", "匝"]
];
export const pinyinInitialCollator = new Intl.Collator("zh-Hans-CN-u-co-pinyin", { sensitivity: "base" });

export function objectDictionaryGroup(name: string): string {
  const first = Array.from(name.trim())[0];
  if (!first) return "#";
  if (/^[a-z]$/i.test(first)) return first.toLocaleUpperCase("en-US");
  if (/^\d$/.test(first)) return "0-9";
  if (/[\u3400-\u9fff]/u.test(first)) {
    let initial = "#";
    for (const [letter, boundary] of pinyinInitialBoundaries) {
      if (pinyinInitialCollator.compare(first, boundary) >= 0) {
        initial = letter;
      } else {
        break;
      }
    }
    return initial;
  }
  return first.toLocaleUpperCase("zh-Hans-CN");
}

export function hasCraftSources(object: GameObject | ObjectDetailData): object is ObjectDetailData {
  return Array.isArray((object as ObjectDetailData).craft_sources);
}

export function isProtectedInitialObject(object: Pick<GameObject, "name" | "type">): boolean {
  return object.type === "element" && PROTECTED_INITIAL_OBJECT_NAMES.has(object.name);
}

export function setsEqual(left: ReadonlySet<number>, right: ReadonlySet<number>): boolean {
  if (left.size !== right.size) return false;
  for (const value of left) {
    if (!right.has(value)) return false;
  }
  return true;
}

export async function cacheCraftSourcesForObject(object: ObjectDetailData): Promise<void> {
  await cacheRecipes(
    object.craft_sources.map((source) => ({
      operation: source.operation,
      ingredientIds: [source.ingredient_a.id, source.ingredient_b.id] as [number, number],
      success: true,
      result: object
    }))
  );
}

export function formatDuration(totalSeconds: number): string {
  const seconds = Math.max(0, Math.floor(totalSeconds));
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  if (hours > 0) return `${hours} 小时 ${minutes} 分`;
  return `${minutes} 分 ${seconds % 60} 秒`;
}

export function formatCompactCountdown(totalSeconds: number): string {
  const seconds = Math.max(0, Math.ceil(totalSeconds));
  const minutes = Math.floor(seconds / 60);
  const rest = seconds % 60;
  return `${minutes}:${String(rest).padStart(2, "0")}`;
}

export function formatMs(value: number): string {
  return `${Math.round(value)}ms`;
}

export function useNow(intervalMs = 1000): number {
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), intervalMs);
    return () => window.clearInterval(timer);
  }, [intervalMs]);

  return now;
}

export function useDebouncedValue<T>(value: T, delayMs: number): T {
  const [debounced, setDebounced] = useState(value);

  useEffect(() => {
    const timeout = window.setTimeout(() => setDebounced(value), delayMs);
    return () => window.clearTimeout(timeout);
  }, [delayMs, value]);

  return debounced;
}

export function useMediaQuery(query: string): boolean {
  const [matches, setMatches] = useState(() =>
    typeof window === "undefined" ? false : window.matchMedia(query).matches
  );

  useEffect(() => {
    const media = window.matchMedia(query);
    const update = () => setMatches(media.matches);
    update();
    media.addEventListener("change", update);
    return () => media.removeEventListener("change", update);
  }, [query]);

  return matches;
}

export function LoadingState({ label = "加载中" }: { label?: string }) {
  return (
    <div className="state-strip">
      <LoaderCircle size={18} className="spin-icon" />
      <span>{label}</span>
    </div>
  );
}

export function EmptyState({ text }: { text: string }) {
  return <div className="empty-state">{text}</div>;
}
