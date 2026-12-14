import { ArrowLeftRight, Download, FlaskConical, ListChecks, LoaderCircle, RefreshCcw, Search, Sparkles, Trash2, X } from "lucide-react";
import { type CSSProperties, type DragEvent, type PointerEvent as ReactPointerEvent, type ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { api, ApiError, type ApiRequestOptions } from "../../api";
import { addCachedObjectCraftSource, cacheRecipe, deleteCachedObject, exportDiscovery, readCachedRecipe, readObjectFavorites, writeMeta, writeObjectFavorites } from "../../db";
import {
  categoryFilterToTabId,
  categoryTabIdToFilter,
  autoCategoryCost,
  createObjectGroup,
  filterObjects,
  isObjectUsable,
  normalizeCategoryTabOrder,
  normalizeObjectGroups,
  normalizeObjectOrder,
  objectDisplayItems,
  objectBanLabel,
  reorderVisibleObjectOrder,
  sortObjects,
  toggleVisibleSelection,
  ungroupObjects,
  type CategoryTabId,
  type ObjectSortMode
} from "../../gameRules";
import { CATEGORY_TAB_ORDER_STORAGE_KEY, DEFAULT_DETAIL_PANE_WIDTH, DEFAULT_FEATURE_PANE_WIDTH, DETAIL_PANE_WIDTH_STORAGE_KEY, FEATURE_PANE_WIDTH_STORAGE_KEY, MAX_DETAIL_PANE_WIDTH, MIN_DETAIL_PANE_WIDTH, MIN_FEATURE_PANE_WIDTH, OBJECT_CUSTOM_ORDER_STORAGE_KEY, OBJECT_GROUPS_STORAGE_KEY, OBJECT_SORT_STORAGE_KEY, OBJECT_VIEW_MODE_STORAGE_KEY, SEARCH_DEBOUNCE_MS, clamp, craftOperationLabel, craftOperationSymbol, errorText, initialObjectSortMode, initialObjectViewMode, initialStoredWidth, isProtectedInitialObject, objectSortOptions, objectViewModeOptions, ownedSlot, slotObject, slotTitle, swapCraftSlots, type CraftSlotItem, type ObjectCategoryFilter, type ObjectViewMode, typeFilterTabs, useDebouncedValue } from "../../shared/common";
import type { CraftIngredientSource, CraftOperation, GameObject, ObjectCategory, ObjectDetail as ObjectDetailData, ObjectGroupPreference, ObjectType, User } from "../../types";
import { ObjectDetail, ObjectGrid } from "../objects/ObjectLibrary";
import { loadObjectDetail } from "../objects/objectDetailCache";

function readStoredStringArray(storageKey: string): string[] {
  if (typeof window === "undefined") return [];
  try {
    const value = JSON.parse(window.localStorage.getItem(storageKey) ?? "[]");
    return Array.isArray(value) ? value.filter((item): item is string => typeof item === "string") : [];
  } catch {
    return [];
  }
}

function readStoredNumberArray(storageKey: string): number[] {
  if (typeof window === "undefined") return [];
  try {
    const value = JSON.parse(window.localStorage.getItem(storageKey) ?? "[]");
    return Array.isArray(value) ? value.filter((item): item is number => Number.isInteger(item) && item > 0) : [];
  } catch {
    return [];
  }
}

function writeStoredArray(storageKey: string, value: Array<string | number>): void {
  window.localStorage.setItem(storageKey, JSON.stringify(value));
}

function readStoredObjectGroups(): ObjectGroupPreference[] {
  if (typeof window === "undefined") return [];
  try {
    const value = JSON.parse(window.localStorage.getItem(OBJECT_GROUPS_STORAGE_KEY) ?? "[]");
    if (!Array.isArray(value)) return [];
    return value
      .filter((item): item is { id: unknown; object_ids: unknown } => Boolean(item && typeof item === "object"))
      .map((item) => ({
        id: String(item.id ?? ""),
        object_ids: Array.isArray(item.object_ids)
          ? item.object_ids.filter((id): id is number => Number.isInteger(id) && id > 0)
          : []
      }));
  } catch {
    return [];
  }
}

function writeStoredObjectGroups(groups: ObjectGroupPreference[]): void {
  window.localStorage.setItem(OBJECT_GROUPS_STORAGE_KEY, JSON.stringify(groups));
}

export function CraftPanel({
  active,
  user,
  objects,
  objectCategories,
  onObjectsChanged,
  onObjectUpsert,
  onObjectsRefresh,
  onObjectCategoriesChanged,
  onObjectCategoriesRefresh,
  onUserChanged,
  onLoadoutsRefresh,
  onToast,
  isNarrowViewport,
  objectCardScale,
  pendingCraftSlot,
  onPendingCraftSlotConsumed,
  sidePanel
}: {
  active: boolean;
  user: User;
  objects: GameObject[];
  objectCategories: ObjectCategory[];
  onObjectsChanged: (objects: GameObject[]) => Promise<void>;
  onObjectUpsert: (object: GameObject) => Promise<void>;
  onObjectsRefresh: (options?: ApiRequestOptions) => Promise<void>;
  onObjectCategoriesChanged: (categories: ObjectCategory[]) => void;
  onObjectCategoriesRefresh: (options?: ApiRequestOptions) => Promise<void>;
  onUserChanged: (options?: ApiRequestOptions) => Promise<void>;
  onLoadoutsRefresh: (options?: ApiRequestOptions) => Promise<void>;
  onToast: (message: string) => void;
  isNarrowViewport: boolean;
  objectCardScale: number;
  pendingCraftSlot: CraftSlotItem | null;
  onPendingCraftSlotConsumed: () => void;
  sidePanel?: ReactNode;
}) {
  const [slots, setSlots] = useState<[CraftSlotItem | null, CraftSlotItem | null]>([null, null]);
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<ObjectType | "all">("all");
  const [categoryFilter, setCategoryFilter] = useState<ObjectCategoryFilter>("all");
  const [categoryTabOrder, setCategoryTabOrder] = useState<CategoryTabId[]>(() => []);
  const [customObjectOrder, setCustomObjectOrder] = useState<number[]>(() => readStoredNumberArray(OBJECT_CUSTOM_ORDER_STORAGE_KEY));
  const [objectGroups, setObjectGroups] = useState<ObjectGroupPreference[]>(() => readStoredObjectGroups());
  const [expandedGroupIds, setExpandedGroupIds] = useState<Set<string>>(() => new Set());
  const [sortMode, setSortMode] = useState<ObjectSortMode>(() => initialObjectSortMode());
  const [viewMode, setViewMode] = useState<ObjectViewMode>(() => initialObjectViewMode());
  const [craftOperation, setCraftOperation] = useState<CraftOperation>("add");
  const [busy, setBusy] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [preferenceSyncing, setPreferenceSyncing] = useState<"push" | "pull" | null>(null);
  const [showSyncConfirm, setShowSyncConfirm] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [resultText, setResultText] = useState("");
  const [resultKind, setResultKind] = useState<"success" | "failed" | "known" | "">("");
  const [manualResultActive, setManualResultActive] = useState(false);
  const [lastNewObjectId, setLastNewObjectId] = useState<number | null>(null);
  const [detail, setDetail] = useState<GameObject | ObjectDetailData | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState("");
  const [destroyTarget, setDestroyTarget] = useState<GameObject | null>(null);
  const [destroying, setDestroying] = useState(false);
  const [destroyError, setDestroyError] = useState("");
  const [selectionMode, setSelectionMode] = useState(false);
  const [selectedObjectIds, setSelectedObjectIds] = useState<Set<number>>(() => new Set());
  const [showBulkDestroyConfirm, setShowBulkDestroyConfirm] = useState(false);
  const [bulkDestroying, setBulkDestroying] = useState(false);
  const [bulkDestroyError, setBulkDestroyError] = useState("");
  const [bulkCategoryId, setBulkCategoryId] = useState<number | "">("");
  const [bulkCategorizing, setBulkCategorizing] = useState(false);
  const [bulkCategoryError, setBulkCategoryError] = useState("");
  const [showAutoCategoryDialog, setShowAutoCategoryDialog] = useState(false);
  const [autoCategoryName, setAutoCategoryName] = useState("");
  const [autoCategoryRequirement, setAutoCategoryRequirement] = useState("");
  const [autoCategorizing, setAutoCategorizing] = useState(false);
  const [autoCategoryError, setAutoCategoryError] = useState("");
  const [mobileAdvancedOpen, setMobileAdvancedOpen] = useState(false);
  const [favoriteIds, setFavoriteIds] = useState<Set<number>>(() => new Set());
  const [pressDetail, setPressDetail] = useState<GameObject | ObjectDetailData | null>(null);
  const [pressDetailLoading, setPressDetailLoading] = useState(false);
  const [pressDetailError, setPressDetailError] = useState("");
  const [detailPaneWidth, setDetailPaneWidth] = useState(() =>
    initialStoredWidth(DETAIL_PANE_WIDTH_STORAGE_KEY, DEFAULT_DETAIL_PANE_WIDTH, MIN_DETAIL_PANE_WIDTH)
  );
  const [featurePaneWidth, setFeaturePaneWidth] = useState(() =>
    initialStoredWidth(FEATURE_PANE_WIDTH_STORAGE_KEY, DEFAULT_FEATURE_PANE_WIDTH, MIN_FEATURE_PANE_WIDTH)
  );
  const [resizingPane, setResizingPane] = useState(false);
  const debouncedQuery = useDebouncedValue(query, SEARCH_DEBOUNCE_MS);
  const searchInputRef = useRef<HTMLInputElement | null>(null);
  const activeRef = useRef(active);
  const objectsRef = useRef(objects);
  const detailRequestId = useRef(0);
  const pressDetailRequestId = useRef(0);
  const recipePreviewRequestId = useRef(0);
  const craftRecoveryTimersRef = useRef<Set<number>>(new Set());
  const nextReplaceSlotRef = useRef<0 | 1>(0);
  const resizeStartRef = useRef<{ x: number; width: number; storageKey: string; min: number } | null>(null);
  const detailPaneWidthRef = useRef(detailPaneWidth);
  const featurePaneWidthRef = useRef(featurePaneWidth);
  const syncCountToday = user.sync_count_today;
  const syncRemainingToday = user.sync_remaining_today;
  const selectedBannedObject = slots.map(slotObject).find((item): item is GameObject => Boolean(item?.is_banned));
  const plazaSlotCount = slots.filter((slot) => slot?.source.kind === "plaza").length;
  const bountyTempSlotCount = slots.filter((slot) => slot?.source.kind === "bounty_temp").length;
  const specialSlotCount = plazaSlotCount + bountyTempSlotCount;
  const hasPlazaSlot = plazaSlotCount > 0;
  const hasBountyTempSlot = bountyTempSlotCount > 0;
  const availableStamina = user.stamina + user.permanent_stamina;
  const craftDisabled = !slots[0] || !slots[1] || busy || availableStamina <= 0 || Boolean(selectedBannedObject);

  useEffect(() => {
    activeRef.current = active;
  }, [active]);

  useEffect(() => {
    objectsRef.current = objects;
  }, [objects]);

  useEffect(() => () => {
    craftRecoveryTimersRef.current.forEach((timer) => window.clearTimeout(timer));
    craftRecoveryTimersRef.current.clear();
  }, []);

  useEffect(() => {
    if (!pendingCraftSlot) return;
    setSlots(([first, second]) => {
      const next: [CraftSlotItem | null, CraftSlotItem | null] = [first, second];
      const replaceIndex = nextReplaceSlotRef.current;
      next[replaceIndex] = pendingCraftSlot;
      nextReplaceSlotRef.current = replaceIndex === 0 ? 1 : 0;
      return next;
    });
    onPendingCraftSlotConsumed();
    const sourceLabel = pendingCraftSlot.source.kind === "plaza" ? "广场对象" : pendingCraftSlot.source.kind === "bounty_temp" ? "临时悬赏材料" : "对象";
    onToast(`已放入${sourceLabel}：${pendingCraftSlot.object.emoji} ${pendingCraftSlot.object.name}`);
  }, [onPendingCraftSlotConsumed, onToast, pendingCraftSlot]);

  useEffect(() => {
    setCategoryTabOrder((current) => {
      const source = current.length ? current : (readStoredStringArray(CATEGORY_TAB_ORDER_STORAGE_KEY) as CategoryTabId[]);
      const next = normalizeCategoryTabOrder(source, objectCategories);
      if (typeof window !== "undefined") {
        try {
          writeStoredArray(CATEGORY_TAB_ORDER_STORAGE_KEY, next);
        } catch {
          onToast("分类 tab 顺序保存失败");
        }
      }
      return next;
    });
  }, [objectCategories, onToast]);

  useEffect(() => {
    setCustomObjectOrder((current) => {
      const next = normalizeObjectOrder(current, objects);
      if (typeof window !== "undefined") {
        try {
          writeStoredArray(OBJECT_CUSTOM_ORDER_STORAGE_KEY, next);
        } catch {
          onToast("自定义排序保存失败");
        }
      }
      return next;
    });
  }, [objects, onToast]);

  useEffect(() => {
    setObjectGroups((current) => {
      const next = normalizeObjectGroups(current, objects);
      if (typeof window !== "undefined") {
        try {
          writeStoredObjectGroups(next);
        } catch {
          onToast("收纳信息保存失败");
        }
      }
      return next;
    });
  }, [objects, onToast]);

  useEffect(() => {
    const groupIds = new Set(objectGroups.map((group) => group.id));
    setExpandedGroupIds((current) => {
      let changed = false;
      const next = new Set<string>();
      current.forEach((id) => {
        if (groupIds.has(id)) {
          next.add(id);
        } else {
          changed = true;
        }
      });
      return changed ? next : current;
    });
  }, [objectGroups]);

  useEffect(() => {
    if (categoryFilter === "all" || categoryFilter === "none" || categoryFilter === "first_craft") return;
    if (!objectCategories.some((category) => category.id === categoryFilter)) setCategoryFilter("all");
  }, [categoryFilter, objectCategories]);

  useEffect(() => {
    if (bulkCategoryId === "") return;
    if (!objectCategories.some((category) => category.id === bulkCategoryId)) setBulkCategoryId("");
  }, [bulkCategoryId, objectCategories]);

  useEffect(() => {
    const objectIds = new Set(objects.map((object) => object.id));
    setSelectedObjectIds((current) => {
      let changed = false;
      const next = new Set<number>();
      current.forEach((id) => {
        if (objectIds.has(id)) {
          next.add(id);
        } else {
          changed = true;
        }
      });
      return changed ? next : current;
    });
  }, [objects]);

  useEffect(() => {
    detailPaneWidthRef.current = detailPaneWidth;
  }, [detailPaneWidth]);

  useEffect(() => {
    featurePaneWidthRef.current = featurePaneWidth;
  }, [featurePaneWidth]);

  useEffect(() => {
    setManualResultActive(false);
  }, [slots, craftOperation]);

  useEffect(() => {
    const [first, second] = slots;
    const requestId = recipePreviewRequestId.current + 1;
    recipePreviewRequestId.current = requestId;
    if (!first || !second || busy || manualResultActive) {
      if (!busy) {
        if (!manualResultActive) {
          setResultText("");
          setResultKind("");
        }
      }
      return;
    }
    readCachedRecipe(craftOperation, first.object.id, second.object.id)
      .then((recipe) => {
        if (recipePreviewRequestId.current !== requestId || busy) return;
        if (!recipe) {
          setResultText("");
          setResultKind("");
          return;
        }
        if (recipe.success) {
          setResultText(`已知公式：${recipe.result.emoji} ${recipe.result.name}`);
          setResultKind("known");
        } else {
          setResultText(`已知失败：${recipe.failure_reason}`);
          setResultKind("known");
        }
      })
      .catch(() => {
        if (recipePreviewRequestId.current === requestId && !busy) {
          setResultText("");
          setResultKind("");
        }
      });
  }, [slots, craftOperation, busy, manualResultActive]);

  useEffect(() => {
    if (!showSyncConfirm) return;
    function handleKeydown(event: globalThis.KeyboardEvent) {
      if (event.key === "Escape" && !syncing && !preferenceSyncing) setShowSyncConfirm(false);
    }
    window.addEventListener("keydown", handleKeydown);
    return () => window.removeEventListener("keydown", handleKeydown);
  }, [preferenceSyncing, showSyncConfirm, syncing]);

  useEffect(() => {
    if (!showAutoCategoryDialog) return;
    function handleKeydown(event: globalThis.KeyboardEvent) {
      if (event.key === "Escape" && !autoCategorizing) closeAutoCategoryDialog();
    }
    window.addEventListener("keydown", handleKeydown);
    return () => window.removeEventListener("keydown", handleKeydown);
  }, [autoCategorizing, showAutoCategoryDialog]);

  useEffect(() => {
    if (!showBulkDestroyConfirm) return;
    function handleKeydown(event: globalThis.KeyboardEvent) {
      if (event.key === "Escape" && !bulkDestroying) cancelBulkDestroyObjects();
    }
    window.addEventListener("keydown", handleKeydown);
    return () => window.removeEventListener("keydown", handleKeydown);
  }, [bulkDestroying, showBulkDestroyConfirm]);

  useEffect(() => {
    if (selectionMode) setMobileAdvancedOpen(true);
  }, [selectionMode]);

  useEffect(() => {
    if (!pressDetail) return;
    function handleKeydown(event: globalThis.KeyboardEvent) {
      if (event.key === "Escape") closePressDetail();
    }
    window.addEventListener("keydown", handleKeydown);
    return () => window.removeEventListener("keydown", handleKeydown);
  }, [pressDetail]);

  function changeSortMode(nextMode: ObjectSortMode) {
    setSortMode(nextMode);
    try {
      window.localStorage.setItem(OBJECT_SORT_STORAGE_KEY, nextMode);
    } catch {
      onToast("排序偏好保存失败");
    }
  }

  function changeViewMode(nextMode: ObjectViewMode) {
    setViewMode(nextMode);
    try {
      window.localStorage.setItem(OBJECT_VIEW_MODE_STORAGE_KEY, nextMode);
    } catch {
      onToast("展示偏好保存失败");
    }
  }

  function changeCategoryTab(tabId: CategoryTabId) {
    setCategoryFilter(categoryTabIdToFilter(tabId));
  }

  function moveCategoryTab(draggedTabId: CategoryTabId, targetTabId: CategoryTabId) {
    if (draggedTabId === targetTabId) return;
    setCategoryTabOrder((current) => {
      const normalized = normalizeCategoryTabOrder(current, objectCategories);
      const withoutDragged = normalized.filter((tabId) => tabId !== draggedTabId);
      const targetIndex = withoutDragged.indexOf(targetTabId);
      if (targetIndex < 0) return normalized;
      withoutDragged.splice(targetIndex, 0, draggedTabId);
      try {
        writeStoredArray(CATEGORY_TAB_ORDER_STORAGE_KEY, withoutDragged);
      } catch {
        onToast("分类 tab 顺序保存失败");
      }
      return withoutDragged;
    });
  }

  function reorderObject(draggedId: number, targetId: number) {
    if (sortMode !== "custom") return;
    const visibleIds = filtered.map((object) => object.id);
    setCustomObjectOrder((current) => {
      const normalized = normalizeObjectOrder(current, objectsRef.current);
      const next = reorderVisibleObjectOrder(normalized, visibleIds, draggedId, targetId);
      try {
        writeStoredArray(OBJECT_CUSTOM_ORDER_STORAGE_KEY, next);
      } catch {
        onToast("自定义排序保存失败");
      }
      return next;
    });
  }

  useEffect(() => {
    let alive = true;
    readObjectFavorites()
      .then((ids) => {
        if (alive) setFavoriteIds(new Set(ids));
      })
      .catch(() => {
        // Favorites are a local convenience; storage errors should not block play.
      });
    return () => {
      alive = false;
    };
  }, []);

  useEffect(() => {
    if (!active) return;
    function handleShortcut(event: globalThis.KeyboardEvent) {
      const target = event.target as HTMLElement | null;
      const isTyping = target?.tagName === "INPUT" || target?.tagName === "TEXTAREA" || target?.tagName === "SELECT";
      if (isTyping || event.key !== "/" || event.metaKey || event.ctrlKey || event.altKey) return;
      event.preventDefault();
      searchInputRef.current?.focus();
      searchInputRef.current?.select();
    }
    window.addEventListener("keydown", handleShortcut);
    return () => window.removeEventListener("keydown", handleShortcut);
  }, [active]);

  useEffect(() => {
    if (!resizingPane) return;
    function handlePointerMove(event: PointerEvent) {
      const start = resizeStartRef.current;
      if (!start) return;
      const nextWidth = clamp(start.width + start.x - event.clientX, start.min, MAX_DETAIL_PANE_WIDTH);
      if (start.storageKey === FEATURE_PANE_WIDTH_STORAGE_KEY) {
        setFeaturePaneWidth(nextWidth);
      } else {
        setDetailPaneWidth(nextWidth);
      }
    }
    function handlePointerUp() {
      const start = resizeStartRef.current;
      if (start) {
        const width =
          start.storageKey === FEATURE_PANE_WIDTH_STORAGE_KEY ? featurePaneWidthRef.current : detailPaneWidthRef.current;
        try {
          window.localStorage.setItem(start.storageKey, String(width));
        } catch {
          onToast("详情栏宽度保存失败");
        }
      }
      resizeStartRef.current = null;
      setResizingPane(false);
    }
    window.addEventListener("pointermove", handlePointerMove);
    window.addEventListener("pointerup", handlePointerUp, { once: true });
    window.addEventListener("pointercancel", handlePointerUp, { once: true });
    return () => {
      window.removeEventListener("pointermove", handlePointerMove);
      window.removeEventListener("pointerup", handlePointerUp);
      window.removeEventListener("pointercancel", handlePointerUp);
    };
  }, [onToast, resizingPane]);

  const filtered = useMemo(() => {
    return sortObjects(filterObjects(objects, debouncedQuery, filter, categoryFilter, { currentUserId: user.id }), sortMode, favoriteIds, {
      categoryTabOrder,
      customObjectOrder
    });
  }, [objects, debouncedQuery, filter, categoryFilter, user.id, sortMode, favoriteIds, categoryTabOrder, customObjectOrder]);
  const objectListResetKey = `${debouncedQuery}\n${filter}\n${categoryFilter}\n${sortMode}\n${viewMode}\n${categoryTabOrder.join(",")}`;
  const displayItems = useMemo(
    () => objectDisplayItems(filtered, objectGroups, expandedGroupIds),
    [expandedGroupIds, filtered, objectGroups]
  );
  const filteredObjectIds = useMemo(() => filtered.map((object) => object.id), [filtered]);
  const allFilteredSelected = filteredObjectIds.length > 0 && filteredObjectIds.every((id) => selectedObjectIds.has(id));
  const selectedObjects = useMemo(
    () => objects.filter((object) => selectedObjectIds.has(object.id)),
    [objects, selectedObjectIds]
  );
  const selectedDestroyableObjects = useMemo(
    () => selectedObjects.filter((object) => !isProtectedInitialObject(object)),
    [selectedObjects]
  );
  const autoCategoryEvaluatedCount = useMemo(() => objects.filter(isObjectUsable).length, [objects]);
  const autoCategoryCostDiamonds = autoCategoryCost(autoCategoryEvaluatedCount);

  async function openDetail(object: GameObject) {
    const requestId = detailRequestId.current + 1;
    detailRequestId.current = requestId;
    setDetail(object);
    setDetailLoading(true);
    setDetailError("");
    try {
      const response = await loadObjectDetail(user.id, object);
      if (detailRequestId.current === requestId) {
        setDetail(response);
      }
    } catch (err) {
      if (detailRequestId.current === requestId) setDetailError(errorText(err));
    } finally {
      if (detailRequestId.current === requestId) setDetailLoading(false);
    }
  }

  function closeDetail() {
    detailRequestId.current += 1;
    setDetail(null);
    setDetailLoading(false);
    setDetailError("");
  }

  async function openPressDetail(object: GameObject) {
    const requestId = pressDetailRequestId.current + 1;
    pressDetailRequestId.current = requestId;
    setPressDetail(object);
    setPressDetailLoading(true);
    setPressDetailError("");
    try {
      const response = await loadObjectDetail(user.id, object);
      if (pressDetailRequestId.current === requestId) {
        setPressDetail(response);
      }
    } catch (err) {
      if (pressDetailRequestId.current === requestId) setPressDetailError(errorText(err));
    } finally {
      if (pressDetailRequestId.current === requestId) setPressDetailLoading(false);
    }
  }

  function closePressDetail() {
    pressDetailRequestId.current += 1;
    setPressDetail(null);
    setPressDetailLoading(false);
    setPressDetailError("");
  }

  function addToSlot(object: GameObject) {
    if (!isObjectUsable(object)) {
      onToast(objectBanLabel(object) || "对象已封禁，无法合成");
      return;
    }
    const slot = ownedSlot(object);
    setSlots(([first, second]) => {
      if (!first) {
        nextReplaceSlotRef.current = 1;
        return [slot, second];
      }
      if (!second) {
        nextReplaceSlotRef.current = 0;
        return [first, slot];
      }
      const next: [CraftSlotItem | null, CraftSlotItem | null] = [first, second];
      const replaceIndex = nextReplaceSlotRef.current;
      next[replaceIndex] = slot;
      nextReplaceSlotRef.current = replaceIndex === 0 ? 1 : 0;
      return next;
    });
  }

  function onDragStart(event: DragEvent, object: GameObject) {
    if (!isObjectUsable(object)) {
      event.preventDefault();
      return;
    }
    event.dataTransfer.setData("text/herocraft-object", String(object.id));
  }

  function onSlotDrop(event: DragEvent, index: 0 | 1) {
    event.preventDefault();
    const id = Number(event.dataTransfer.getData("text/herocraft-object"));
    const object = objects.find((item) => item.id === id);
    if (!object) return;
    if (!isObjectUsable(object)) {
      onToast(objectBanLabel(object) || "对象已封禁，无法合成");
      return;
    }
    setSlots((current) => {
      const next: [CraftSlotItem | null, CraftSlotItem | null] = [...current];
      next[index] = ownedSlot(object);
      nextReplaceSlotRef.current = index === 0 ? 1 : 0;
      return next;
    });
  }

  function clearSlots() {
    nextReplaceSlotRef.current = 0;
    setSlots([null, null]);
  }

  function clearSlot(index: 0 | 1) {
    setSlots((current) => {
      const next: [CraftSlotItem | null, CraftSlotItem | null] = [...current];
      next[index] = null;
      return next;
    });
  }

  function toggleCraftOperation() {
    setCraftOperation((current) => (current === "add" ? "subtract" : "add"));
  }

  function swapSlots() {
    setSlots(swapCraftSlots);
  }

  function toggleFavorite(object: GameObject) {
    setFavoriteIds((current) => {
      const next = new Set(current);
      if (next.has(object.id)) {
        next.delete(object.id);
      } else {
        next.add(object.id);
      }
      void writeObjectFavorites([...next]).catch(() => onToast("收藏保存失败"));
      return next;
    });
  }

  function toggleSelectionMode() {
    setSelectionMode((current) => {
      if (current) {
        setSelectedObjectIds(new Set());
        setBulkDestroyError("");
        setBulkCategoryError("");
        setShowBulkDestroyConfirm(false);
      }
      return !current;
    });
  }

  function toggleObjectSelection(object: GameObject) {
    setSelectedObjectIds((current) => {
      const next = new Set(current);
      if (next.has(object.id)) {
        next.delete(object.id);
      } else {
        next.add(object.id);
      }
      return next;
    });
  }

  function toggleFilteredSelection() {
    setSelectedObjectIds((current) => toggleVisibleSelection(current, filteredObjectIds));
  }

  function toggleGroupSelection(objectIds: number[]) {
    setSelectedObjectIds((current) => {
      const next = new Set(current);
      const selectableIds = objectIds.filter((id) => objectsRef.current.some((object) => object.id === id));
      const selected = selectableIds.length > 0 && selectableIds.every((id) => next.has(id));
      selectableIds.forEach((id) => {
        if (selected) {
          next.delete(id);
        } else {
          next.add(id);
        }
      });
      return next;
    });
  }

  function toggleGroupExpanded(groupId: string) {
    setExpandedGroupIds((current) => {
      const next = new Set(current);
      if (next.has(groupId)) {
        next.delete(groupId);
      } else {
        next.add(groupId);
      }
      return next;
    });
  }

  function createGroupFromSelection() {
    if (selectedObjectIds.size < 2) {
      onToast("至少选择 2 个对象才能收纳");
      return;
    }
    const nextGroupId = `group-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;
    setObjectGroups((current) => {
      const next = createObjectGroup(current, [...selectedObjectIds], filteredObjectIds, objectsRef.current, nextGroupId);
      try {
        writeStoredObjectGroups(next);
      } catch {
        onToast("收纳信息保存失败");
      }
      return next;
    });
    setExpandedGroupIds((current) => {
      const next = new Set(current);
      next.delete(nextGroupId);
      return next;
    });
    setSelectionMode(false);
    setSelectedObjectIds(new Set());
    onToast("已收纳同类项");
  }

  function ungroupSelection() {
    if (!selectedObjectIds.size) return;
    setObjectGroups((current) => {
      const next = ungroupObjects(current, [...selectedObjectIds], objectsRef.current);
      try {
        writeStoredObjectGroups(next);
      } catch {
        onToast("收纳信息保存失败");
      }
      return next;
    });
    onToast("已取消收纳");
  }

  function requestBulkDestroyObjects() {
    if (!selectedDestroyableObjects.length) {
      onToast("已选对象中没有可删除对象");
      return;
    }
    setBulkDestroyError("");
    setShowBulkDestroyConfirm(true);
  }

  function cancelBulkDestroyObjects() {
    if (bulkDestroying) return;
    setShowBulkDestroyConfirm(false);
    setBulkDestroyError("");
  }

  function requestDestroyObject(object: GameObject) {
    setDestroyTarget(object);
    setDestroyError("");
  }

  function cancelDestroyObject() {
    if (destroying) return;
    setDestroyTarget(null);
    setDestroyError("");
  }

  async function updateObjectEverywhere(updatedObject: GameObject) {
    const nextObjects = objectsRef.current.map((item) => (item.id === updatedObject.id ? updatedObject : item));
    await onObjectsChanged(nextObjects);
    setDetail((current) => (current?.id === updatedObject.id ? { ...current, category_ids: updatedObject.category_ids } : current));
    setPressDetail((current) => (current?.id === updatedObject.id ? { ...current, category_ids: updatedObject.category_ids } : current));
  }

  async function addCategoryToSelectedObjects() {
    if (bulkCategoryId === "" || !selectedObjects.length) return;
    const category = objectCategories.find((item) => item.id === bulkCategoryId);
    if (!category) {
      setBulkCategoryError("请选择有效分类");
      return;
    }
    const targets = selectedObjects.filter((object) => !object.category_ids.includes(bulkCategoryId));
    if (!targets.length) {
      onToast("已选对象都在该分类中");
      return;
    }
    setBulkCategorizing(true);
    setBulkCategoryError("");
    const updatedObjects: GameObject[] = [];
    const failed: Array<{ object: GameObject; message: string }> = [];
    for (const target of targets) {
      const nextCategoryIds = Array.from(new Set([...target.category_ids, bulkCategoryId]));
      try {
        const updatedObject = await api.updateObjectCategories(target.id, nextCategoryIds);
        updatedObjects.push(updatedObject);
      } catch (err) {
        failed.push({ object: target, message: errorText(err) });
      }
    }
    try {
      if (updatedObjects.length) {
        const updatedById = new Map(updatedObjects.map((object) => [object.id, object]));
        await onObjectsChanged(objectsRef.current.map((item) => updatedById.get(item.id) ?? item));
        setDetail((current) => {
          if (!current) return current;
          const updated = updatedById.get(current.id);
          return updated ? { ...current, category_ids: updated.category_ids } : current;
        });
        setPressDetail((current) => {
          if (!current) return current;
          const updated = updatedById.get(current.id);
          return updated ? { ...current, category_ids: updated.category_ids } : current;
        });
      }
      if (failed.length) {
        setSelectedObjectIds(new Set(failed.map((item) => item.object.id)));
        setBulkCategoryError(
          `已添加 ${updatedObjects.length} 个，${failed.length} 个失败：${failed
            .slice(0, 3)
            .map((item) => `${item.object.emoji} ${item.object.name}（${item.message}）`)
            .join("；")}${failed.length > 3 ? "；更多失败对象仍保留选中" : ""}`
        );
      } else {
        onToast(`已添加到分类：${category.name}`);
      }
    } finally {
      setBulkCategorizing(false);
    }
  }

  function openAutoCategoryDialog() {
    setAutoCategoryError("");
    setShowAutoCategoryDialog(true);
  }

  function closeAutoCategoryDialog() {
    if (autoCategorizing) return;
    setShowAutoCategoryDialog(false);
    setAutoCategoryError("");
  }

  async function submitAutoCategory() {
    const name = autoCategoryName.trim();
    const requirement = autoCategoryRequirement.trim();
    if (!name) {
      setAutoCategoryError("请输入分类名");
      return;
    }
    if (!requirement) {
      setAutoCategoryError("请输入分类要求");
      return;
    }
    if (requirement.length > 50) {
      setAutoCategoryError("分类要求不能超过 50 个字符");
      return;
    }
    if (user.diamonds < autoCategoryCostDiamonds) {
      setAutoCategoryError("钻石不足");
      return;
    }
    setAutoCategorizing(true);
    setAutoCategoryError("");
    try {
      const response = await api.autoClassifyObjectCategory(name, requirement);
      const categoryId = response.category.id;
      const nextCategories = objectCategories.some((category) => category.id === categoryId)
        ? objectCategories.map((category) => (category.id === categoryId ? response.category : category))
        : [...objectCategories, response.category].sort((left, right) => left.name.localeCompare(right.name) || left.id - right.id);
      onObjectCategoriesChanged(nextCategories);

      const matchedIds = new Set(response.matched_object_ids);
      if (matchedIds.size) {
        const nextObjects = objectsRef.current.map((object) =>
          matchedIds.has(object.id)
            ? { ...object, category_ids: Array.from(new Set([...object.category_ids, categoryId])) }
            : object
        );
        await onObjectsChanged(nextObjects);
        setDetail((current) =>
          current && matchedIds.has(current.id)
            ? { ...current, category_ids: Array.from(new Set([...current.category_ids, categoryId])) }
            : current
        );
        setPressDetail((current) =>
          current && matchedIds.has(current.id)
            ? { ...current, category_ids: Array.from(new Set([...current.category_ids, categoryId])) }
            : current
        );
      }
      setCategoryFilter(categoryId);
      await onUserChanged();
      setShowAutoCategoryDialog(false);
      setAutoCategoryName("");
      setAutoCategoryRequirement("");
      onToast(
        response.matched_count
          ? `AI分类完成：命中 ${response.matched_count} 个对象，新增 ${response.assigned_count} 个归属`
          : "AI分类完成：没有对象符合要求"
      );
    } catch (err) {
      setAutoCategoryError(errorText(err));
    } finally {
      setAutoCategorizing(false);
    }
  }

  async function applyDestroyedObjects(targets: GameObject[]) {
    if (!targets.length) return;
    const targetIds = new Set(targets.map((target) => target.id));
    const nextObjects = objectsRef.current.filter((item) => !targetIds.has(item.id));
    await onObjectsChanged(nextObjects);
    await Promise.all(targets.map((target) => deleteCachedObject(target.id)));
    setSlots(([first, second]) => [
      first && targetIds.has(first.object.id) ? null : first,
      second && targetIds.has(second.object.id) ? null : second
    ]);
    setFavoriteIds((current) => {
      if (![...targetIds].some((id) => current.has(id))) return current;
      const next = new Set(current);
      targetIds.forEach((id) => next.delete(id));
      void writeObjectFavorites([...next]).catch(() => onToast("收藏保存失败"));
      return next;
    });
    setSelectedObjectIds((current) => {
      if (![...targetIds].some((id) => current.has(id))) return current;
      const next = new Set(current);
      targetIds.forEach((id) => next.delete(id));
      return next;
    });
    if (detail && targetIds.has(detail.id)) closeDetail();
    if (pressDetail && targetIds.has(pressDetail.id)) closePressDetail();
  }

  async function confirmDestroyObject() {
    if (!destroyTarget) return;
    const target = destroyTarget;
    setDestroying(true);
    setDestroyError("");
    try {
      const response = await api.destroyObject(target.id);
      await applyDestroyedObjects([target]);
      await Promise.all([onUserChanged(), onLoadoutsRefresh()]);
      setDestroyTarget(null);
      onToast(`已销毁：${target.emoji} ${target.name}，许愿值 ${response.wish_points}`);
    } catch (err) {
      setDestroyError(errorText(err));
    } finally {
      setDestroying(false);
    }
  }

  async function confirmBulkDestroyObjects() {
    const targets = selectedDestroyableObjects;
    if (!targets.length) return;
    setBulkDestroying(true);
    setBulkDestroyError("");
    const destroyed: GameObject[] = [];
    let latestWishPoints: number | null = null;
    const failed: Array<{ object: GameObject; message: string }> = [];
    for (const target of targets) {
      try {
        const response = await api.destroyObject(target.id);
        latestWishPoints = response.wish_points;
        destroyed.push(target);
      } catch (err) {
        failed.push({ object: target, message: errorText(err) });
      }
    }
    try {
      if (destroyed.length) {
        await applyDestroyedObjects(destroyed);
        await Promise.all([onUserChanged(), onLoadoutsRefresh()]);
      }
      if (failed.length) {
        setSelectedObjectIds(new Set(failed.map((item) => item.object.id)));
        setBulkDestroyError(
          `已删除 ${destroyed.length} 个，${failed.length} 个失败：${failed
            .slice(0, 3)
            .map((item) => `${item.object.emoji} ${item.object.name}（${item.message}）`)
            .join("；")}${failed.length > 3 ? "；更多失败对象仍保留选中" : ""}`
        );
      } else {
        setShowBulkDestroyConfirm(false);
        setSelectionMode(false);
        onToast(
          latestWishPoints === null
            ? `已批量删除 ${destroyed.length} 个对象`
            : `已批量删除 ${destroyed.length} 个对象，许愿值 ${latestWishPoints}`
        );
      }
    } finally {
      setBulkDestroying(false);
    }
  }

  async function craft() {
    const [first, second] = slots;
    if (!first || !second) return;
    if (selectedBannedObject) {
      setResultText(objectBanLabel(selectedBannedObject) || "对象已封禁，无法合成");
      setResultKind("failed");
      setManualResultActive(true);
      return;
    }
    if (availableStamina <= 0) {
      setResultText("体力不足");
      setResultKind("failed");
      setManualResultActive(true);
      return;
    }
    setBusy(true);
    setResultText("");
    setResultKind("");
    setManualResultActive(false);
    try {
      if (specialSlotCount > 1) {
        throw new Error("一次合成只能使用 1 个特殊对象");
      }
      const ingredientIds: [number, number] = [first.object.id, second.object.id];
      const response = hasPlazaSlot || hasBountyTempSlot
        ? await api.plazaCraft(
            [first, second].map((slot): CraftIngredientSource => ({
              object_id: slot.object.id,
              source: slot.source.kind,
              plaza_display_id: slot.source.kind === "plaza" ? slot.source.displayId : null,
              bounty_temp_material_id: slot.source.kind === "bounty_temp" ? slot.source.tempMaterialId : null
            })),
            craftOperation,
            { suppressRecoverableError: true }
          )
        : await api.craft(ingredientIds, craftOperation, { suppressRecoverableError: true });
      if (response.success && response.result) {
        const result = response.result;
        void cacheRecipe({
          operation: craftOperation,
          ingredientIds,
          success: true,
          result
        }).catch(() => onToast("本地公式缓存失败"));
        void onObjectUpsert(result).catch(() => onToast("本地对象缓存失败"));
        setCustomObjectOrder((current) => {
          if (current.includes(result.id)) return current;
          const next = [...current, result.id];
          try {
            writeStoredArray(OBJECT_CUSTOM_ORDER_STORAGE_KEY, next);
          } catch {
            onToast("自定义排序保存失败");
          }
          return next;
        });
        setResultText(`${result.emoji} ${result.name}`);
        setResultKind("success");
        setManualResultActive(true);
        setLastNewObjectId(result.id);
        window.setTimeout(() => setLastNewObjectId(null), 2600);
        void onUserChanged({ suppressRecoverableError: true, timeoutMs: 15_000 }).catch(() => undefined);
        void addCachedObjectCraftSource(user.id, result, {
          operation: craftOperation,
          ingredient_a: first.object,
          ingredient_b: second.object
        })
          .catch(() => undefined)
          .finally(() => void openDetail(result));
        if (!activeRef.current) onToast(`合成完成：${result.emoji} ${result.name}`);
      } else {
        const failureText = response.failure_reason ?? "合成失败";
        void cacheRecipe({
          operation: craftOperation,
          ingredientIds,
          success: false,
          failure_reason: failureText
        }).catch(() => onToast("本地公式缓存失败"));
        setResultText(failureText);
        setResultKind("failed");
        setManualResultActive(true);
        if (!activeRef.current) onToast(`合成失败：${failureText}`);
      }
    } catch (err) {
      const uncertainResult = err instanceof ApiError && (err.status === 0 || err.status === 408);
      const failureText = uncertainResult
        ? "连接中断，已解除等待；服务端可能仍在完成本次合成，稍后会自动同步"
        : errorText(err);
      setResultText(failureText);
      setResultKind("failed");
      setManualResultActive(true);
      if (uncertainResult) scheduleCraftRecovery();
      if (!activeRef.current) onToast(`合成失败：${failureText}`);
    } finally {
      setBusy(false);
    }
  }

  function scheduleCraftRecovery() {
    [3_000, 30_000, 75_000].forEach((delay) => {
      const timer = window.setTimeout(() => {
        craftRecoveryTimersRef.current.delete(timer);
        void Promise.allSettled([
          onObjectsRefresh({ suppressRecoverableError: true, timeoutMs: 30_000 }),
          onUserChanged({ suppressRecoverableError: true, timeoutMs: 15_000 })
        ]);
      }, delay);
      craftRecoveryTimersRef.current.add(timer);
    });
  }

  async function manualSync() {
    if (syncRemainingToday <= 0) {
      onToast("今日手动同步次数已用完");
      setShowSyncConfirm(false);
      return;
    }
    setSyncing(true);
    try {
      let page = 1;
      let all: GameObject[] = [];
      let total = 0;
      do {
        const response = await api.syncPull(page, 200);
        total = response.total;
        all = [...all, ...response.items];
        onToast(`同步 ${Math.min(all.length, total)}/${total}`);
        page += 1;
      } while (all.length < total);
      await onObjectsChanged(all);
      await writeMeta("last_sync_at", new Date().toISOString());
      await onUserChanged();
      setShowSyncConfirm(false);
      onToast("同步完成");
    } catch (err) {
      onToast(errorText(err));
    } finally {
      setSyncing(false);
    }
  }

  async function pushObjectPreferences() {
    setPreferenceSyncing("push");
    try {
      const response = await api.updateObjectPreferences({
        category_tab_order: categoryTabOrder,
        object_order: customObjectOrder,
        object_groups: objectGroups
      });
      const nextTabOrder = normalizeCategoryTabOrder(response.category_tab_order, objectCategories);
      const nextObjectOrder = normalizeObjectOrder(response.object_order, objectsRef.current);
      const nextObjectGroups = normalizeObjectGroups(response.object_groups, objectsRef.current);
      setCategoryTabOrder(nextTabOrder);
      setCustomObjectOrder(nextObjectOrder);
      setObjectGroups(nextObjectGroups);
      writeStoredArray(CATEGORY_TAB_ORDER_STORAGE_KEY, nextTabOrder);
      writeStoredArray(OBJECT_CUSTOM_ORDER_STORAGE_KEY, nextObjectOrder);
      writeStoredObjectGroups(nextObjectGroups);
      onToast("本机收纳信息已上传");
    } catch (err) {
      onToast(errorText(err));
    } finally {
      setPreferenceSyncing(null);
    }
  }

  async function pullObjectPreferences() {
    setPreferenceSyncing("pull");
    try {
      const response = await api.objectPreferences();
      const nextTabOrder = normalizeCategoryTabOrder(response.category_tab_order, objectCategories);
      const nextObjectOrder = normalizeObjectOrder(response.object_order, objectsRef.current);
      const nextObjectGroups = normalizeObjectGroups(response.object_groups, objectsRef.current);
      setCategoryTabOrder(nextTabOrder);
      setCustomObjectOrder(nextObjectOrder);
      setObjectGroups(nextObjectGroups);
      writeStoredArray(CATEGORY_TAB_ORDER_STORAGE_KEY, nextTabOrder);
      writeStoredArray(OBJECT_CUSTOM_ORDER_STORAGE_KEY, nextObjectOrder);
      writeStoredObjectGroups(nextObjectGroups);
      if (!nextTabOrder.includes(categoryFilterToTabId(categoryFilter))) setCategoryFilter("all");
      onToast("服务器收纳信息已拉取");
    } catch (err) {
      onToast(errorText(err));
    } finally {
      setPreferenceSyncing(null);
    }
  }

  async function downloadExport() {
    setExporting(true);
    try {
      const blob = await exportDiscovery();
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = `herocraft-discovery-${Date.now()}.json`;
      link.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      onToast(errorText(err));
    } finally {
      setExporting(false);
    }
  }

  const hasSidePanel = sidePanel !== null && sidePanel !== undefined;
  const detailTitleId = !hasSidePanel && detail ? `object-detail-title-${detail.id}` : undefined;
  const craftActionLabel = craftOperationLabel(craftOperation);
  const activePaneWidth = hasSidePanel ? featurePaneWidth : detailPaneWidth;
  const activePaneStorageKey = hasSidePanel ? FEATURE_PANE_WIDTH_STORAGE_KEY : DETAIL_PANE_WIDTH_STORAGE_KEY;
  const activePaneMinWidth = hasSidePanel ? MIN_FEATURE_PANE_WIDTH : MIN_DETAIL_PANE_WIDTH;

  function beginPaneResize(event: ReactPointerEvent<HTMLButtonElement>) {
    if (window.matchMedia("(max-width: 860px)").matches) return;
    event.preventDefault();
    resizeStartRef.current = {
      x: event.clientX,
      width: activePaneWidth,
      storageKey: activePaneStorageKey,
      min: activePaneMinWidth
    };
    setResizingPane(true);
  }

  function nudgePaneWidth(delta: number) {
    const nextWidth = clamp(activePaneWidth + delta, activePaneMinWidth, MAX_DETAIL_PANE_WIDTH);
    if (hasSidePanel) {
      setFeaturePaneWidth(nextWidth);
    } else {
      setDetailPaneWidth(nextWidth);
    }
    try {
      window.localStorage.setItem(activePaneStorageKey, String(nextWidth));
    } catch {
      onToast("详情栏宽度保存失败");
    }
  }

  return (
    <section
      className={[hasSidePanel ? "tool-layout side-page-open" : "tool-layout", resizingPane ? "resizing-detail-pane" : ""]
        .filter(Boolean)
        .join(" ")}
      style={{ "--detail-pane-width": `${detailPaneWidth}px`, "--feature-pane-width": `${featurePaneWidth}px` } as CSSProperties}
    >
      <div className="craft-zone">
        <div className="craft-sticky-panel">
          <div className="section-heading">
            <h2>合成台</h2>
          </div>

          <div className="slots-row">
            <button
              className={slots[0] ? "craft-slot filled" : "craft-slot"}
              onDragOver={(event) => event.preventDefault()}
              onDrop={(event) => onSlotDrop(event, 0)}
              onClick={() => clearSlot(0)}
            >
              <span>{slots[0]?.object.emoji ?? "＋"}</span>
              <strong>{slotTitle(slots[0])}</strong>
            </button>
            <div className="craft-operator-stack">
              <button
                className="craft-operator-button"
                onClick={toggleCraftOperation}
                title="切换加法/减法合成"
                aria-label={`当前为${craftOperationLabel(craftOperation)}，点击切换`}
              >
                {craftOperationSymbol(craftOperation)}
              </button>
              <button
                className="craft-swap-button"
                onClick={swapSlots}
                disabled={busy || !slots[0] || !slots[1]}
                title="调换材料顺序"
                aria-label="调换两个合成材料的顺序"
              >
                <ArrowLeftRight size={15} />
              </button>
            </div>
            <button
              className={slots[1] ? "craft-slot filled" : "craft-slot"}
              onDragOver={(event) => event.preventDefault()}
              onDrop={(event) => onSlotDrop(event, 1)}
              onClick={() => clearSlot(1)}
            >
              <span>{slots[1]?.object.emoji ?? "＋"}</span>
              <strong>{slotTitle(slots[1])}</strong>
            </button>
            <button className={busy ? "combine-button busy" : "combine-button"} onClick={craft} disabled={craftDisabled}>
              {busy ? <LoaderCircle size={20} className="spin-icon" /> : <FlaskConical size={20} />}
              {busy ? `${craftActionLabel}中` : selectedBannedObject ? "对象封禁" : availableStamina <= 0 ? "体力不足" : craftActionLabel}
            </button>
            <button
              className="icon-button"
              onClick={clearSlots}
              disabled={busy || (!slots[0] && !slots[1])}
              title="清空槽位"
              aria-label="清空槽位"
            >
              <X size={18} />
            </button>
          </div>

          {resultText && <div className={`result-strip ${resultKind}`}>{resultText}</div>}

          <div className="mobile-sticky-search-row">
            <div className="search-box mobile-sticky-search">
              <Search size={16} />
              <input
                ref={searchInputRef}
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder="搜索对象，按 / 快捷聚焦"
                aria-label="搜索对象"
              />
              <button
                className="search-clear-button"
                onClick={() => setQuery("")}
                disabled={!query}
                title="清空搜索"
                aria-label="清空搜索"
              >
                <Trash2 size={15} />
              </button>
            </div>
            <button
              className={mobileAdvancedOpen ? "icon-text-button mobile-filter-toggle active" : "icon-text-button mobile-filter-toggle"}
              onClick={() => setMobileAdvancedOpen((current) => !current)}
              aria-expanded={mobileAdvancedOpen}
            >
              <ListChecks size={16} />
              {mobileAdvancedOpen ? "收起" : "筛选"}
            </button>
          </div>
        </div>

        <div
          className={[
            selectionMode ? "library-toolbar selecting" : "library-toolbar",
            mobileAdvancedOpen ? "mobile-open" : "mobile-collapsed"
          ]
            .filter(Boolean)
            .join(" ")}
        >
          <div className="library-toolbar-row library-toolbar-primary">
            <div className="segmented type-tabs" role="tablist" aria-label="对象类型">
              {typeFilterTabs.map((item) => (
                <button
                  key={item.value}
                  className={filter === item.value ? "active" : ""}
                  onClick={() => setFilter(item.value)}
                  role="tab"
                  aria-selected={filter === item.value}
                >
                  {item.label}
                </button>
              ))}
            </div>
          </div>
          <div className="library-toolbar-row library-toolbar-secondary">
            <label className="sort-control">
              <span>排序</span>
              <select value={sortMode} onChange={(event) => changeSortMode(event.target.value as ObjectSortMode)}>
                {objectSortOptions.map((item) => (
                  <option key={item.value} value={item.value}>
                    {item.label}
                  </option>
                ))}
              </select>
            </label>
            <div className="segmented view-mode-tabs" role="tablist" aria-label="展示模式">
              {objectViewModeOptions.map((item) => (
                <button
                  key={item.value}
                  className={viewMode === item.value ? "active" : ""}
                  onClick={() => changeViewMode(item.value)}
                  role="tab"
                  aria-selected={viewMode === item.value}
                >
                  {item.label}
                </button>
              ))}
            </div>
            <button
              className={selectionMode ? "icon-text-button active" : "icon-text-button"}
              onClick={toggleSelectionMode}
              aria-pressed={selectionMode}
            >
              <ListChecks size={16} />
              {selectionMode ? `已选 ${selectedObjects.length}` : "多选"}
            </button>
          {selectionMode && (
              <>
                <button
                  className="icon-text-button"
                  onClick={toggleFilteredSelection}
                  disabled={!filteredObjectIds.length}
                  aria-pressed={allFilteredSelected}
                >
                  <ListChecks size={16} />
                  {allFilteredSelected ? "取消当前筛选" : "全选当前筛选"}
                </button>
                <label className="sort-control bulk-category-control">
                  <span>批量</span>
                  <select
                    value={bulkCategoryId === "" ? "" : String(bulkCategoryId)}
                    onChange={(event) => setBulkCategoryId(event.target.value ? Number(event.target.value) : "")}
                    disabled={!objectCategories.length || bulkCategorizing}
                    aria-label="批量添加分类"
                  >
                    <option value="">{objectCategories.length ? "选择分类" : "暂无分类"}</option>
                    {objectCategories.map((category) => (
                      <option key={category.id} value={category.id}>
                        {category.name}
                      </option>
                    ))}
                  </select>
                </label>
                <button
                  className="icon-text-button"
                  onClick={() => void addCategoryToSelectedObjects()}
                  disabled={!selectedObjects.length || bulkCategoryId === "" || bulkCategorizing}
                >
                  {bulkCategorizing ? <LoaderCircle size={16} className="spin-icon" /> : <ListChecks size={16} />}
                  {bulkCategorizing ? "添加中" : "添加分类"}
                </button>
                <button className="icon-text-button" onClick={createGroupFromSelection} disabled={selectedObjects.length < 2}>
                  <ListChecks size={16} />
                  收纳同类项
                </button>
                <button className="icon-text-button" onClick={ungroupSelection} disabled={!selectedObjects.length}>
                  <X size={16} />
                  取消收纳
                </button>
                <button
                  className="danger-button subtle"
                  onClick={requestBulkDestroyObjects}
                  disabled={!selectedDestroyableObjects.length || bulkDestroying}
                  title={selectedDestroyableObjects.length ? "批量删除已选对象" : "没有可删除对象"}
                >
                  <Trash2 size={16} />
                  删除
                </button>
                <button className="text-button compact-action" onClick={toggleSelectionMode} disabled={bulkDestroying}>
                  取消
                </button>
              </>
            )}
            <button className="icon-text-button" onClick={() => setShowSyncConfirm(true)} disabled={syncing}>
              <RefreshCcw size={16} />
              {syncing ? "同步中" : "同步"}
            </button>
            <button className="icon-text-button" onClick={openAutoCategoryDialog} disabled={autoCategorizing}>
              <Sparkles size={16} />
              {autoCategorizing ? "分类中" : "AI分类"}
            </button>
            <button className="icon-text-button" onClick={downloadExport} disabled={exporting}>
              <Download size={16} />
              {exporting ? "导出中" : "导出"}
            </button>
          </div>
          {selectionMode && bulkCategoryError && <p className="toolbar-error">{bulkCategoryError}</p>}
        </div>

        <CategoryTabBar
          tabs={categoryTabOrder}
          categories={objectCategories}
          activeTab={categoryFilterToTabId(categoryFilter)}
          onSelect={changeCategoryTab}
          onMove={moveCategoryTab}
        />

        <ObjectGrid
          objects={filtered}
          items={displayItems}
          favoriteIds={favoriteIds}
          onPick={addToSlot}
          onDetail={(object) => void openDetail(object)}
          onDragStart={onDragStart}
          onToggleFavorite={toggleFavorite}
          highlightId={lastNewObjectId}
          viewMode={viewMode}
          sortMode={sortMode}
          resetKey={objectListResetKey}
          cardScale={objectCardScale}
          mobileLongPressEnabled={isNarrowViewport}
          onLongPressDetail={(object) => void openPressDetail(object)}
          selectionMode={selectionMode}
          selectedIds={selectedObjectIds}
          onToggleSelection={toggleObjectSelection}
          reorderMode={sortMode === "custom"}
          onReorderObject={reorderObject}
          onToggleGroup={toggleGroupExpanded}
          onToggleGroupSelection={(item) => toggleGroupSelection(item.objects.map((object) => object.id))}
        />
        <div className="object-library-footer">
          <span>对象 {user.object_storage_count} / {user.object_storage_limit}</span>
        </div>
      </div>

      <aside
        className={[
          detail || hasSidePanel ? "detail-pane open" : "detail-pane",
          hasSidePanel ? "feature-pane" : "",
          detail && !hasSidePanel && viewMode === "compact" ? "compact-detail-pane" : ""
        ]
          .filter(Boolean)
          .join(" ")}
        aria-labelledby={detailTitleId}
        aria-label={hasSidePanel ? "功能页面" : undefined}
      >
        <button
          className="detail-resize-handle"
          onPointerDown={beginPaneResize}
          onKeyDown={(event) => {
            if (event.key === "ArrowLeft") {
              event.preventDefault();
              nudgePaneWidth(24);
            } else if (event.key === "ArrowRight") {
              event.preventDefault();
              nudgePaneWidth(-24);
            }
          }}
          title="拖动调整详情栏宽度"
          aria-label="调整详情栏宽度"
        />
        {hasSidePanel ? (
          <div className="detail-scroll side-panel-scroll">{sidePanel}</div>
        ) : (
          <>
            <div className="detail-pane-header">
              <h2>对象详情</h2>
              {detail && (
                <button className="icon-button detail-close" onClick={closeDetail} title="关闭详情" aria-label="关闭详情">
                  <X size={18} />
                </button>
              )}
            </div>
            <div className="detail-scroll">
              {detail ? (
                <ObjectDetail
                  object={detail}
                  userId={user.id}
                  categories={objectCategories}
                  titleId={detailTitleId}
                  loading={detailLoading}
                  error={detailError}
                  onDestroy={requestDestroyObject}
                  onObjectChanged={(object) => void updateObjectEverywhere(object)}
                  onCategoryDeleted={(categoryId) => {
                    void onObjectsChanged(
                      objectsRef.current.map((item) => ({
                        ...item,
                        category_ids: item.category_ids.filter((id) => id !== categoryId)
                      }))
                    );
                  }}
                  onCategoriesChanged={onObjectCategoriesChanged}
                  onCategoriesRefresh={onObjectCategoriesRefresh}
                  onToast={onToast}
                />
              ) : (
                <p className="muted">选择一个对象</p>
              )}
            </div>
          </>
        )}
      </aside>
      {pressDetail && (
        <div className="modal-backdrop object-detail-modal-backdrop" role="presentation" onMouseDown={closePressDetail}>
          <section
            className="object-detail-modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby={`press-object-detail-title-${pressDetail.id}`}
            onMouseDown={(event) => event.stopPropagation()}
          >
            <div className="detail-pane-header">
              <h2>对象详情</h2>
              <button className="icon-button detail-close" onClick={closePressDetail} title="关闭详情" aria-label="关闭详情">
                <X size={18} />
              </button>
            </div>
            <div className="detail-scroll">
              <ObjectDetail
                object={pressDetail}
                userId={user.id}
                categories={objectCategories}
                titleId={`press-object-detail-title-${pressDetail.id}`}
                loading={pressDetailLoading}
                error={pressDetailError}
                onDestroy={requestDestroyObject}
                onObjectChanged={(object) => void updateObjectEverywhere(object)}
                onCategoryDeleted={(categoryId) => {
                  void onObjectsChanged(
                    objectsRef.current.map((item) => ({
                      ...item,
                      category_ids: item.category_ids.filter((id) => id !== categoryId)
                    }))
                  );
                }}
                onCategoriesChanged={onObjectCategoriesChanged}
                onCategoriesRefresh={onObjectCategoriesRefresh}
                onToast={onToast}
              />
            </div>
          </section>
        </div>
      )}
      {showSyncConfirm && (
        <div className="modal-backdrop" role="presentation" onMouseDown={() => !syncing && !preferenceSyncing && setShowSyncConfirm(false)}>
          <section
            className="confirm-dialog sync-confirm-dialog"
            role="dialog"
            aria-modal="true"
            aria-labelledby="sync-confirm-title"
            onMouseDown={(event) => event.stopPropagation()}
          >
            <div className="confirm-dialog-header">
              <RefreshCcw size={20} />
              <h3 id="sync-confirm-title">确认同步</h3>
            </div>
            <p>对象同步会从服务器拉取你的已发现对象并消耗今日同步次数；收纳信息只处理分类 tab、自定义排序和同类项收纳组。</p>
            <div className="sync-confirm-stats">
              <span>今日已用 <strong>{syncCountToday}</strong> 次</span>
              <span>剩余 <strong>{syncRemainingToday}</strong> 次</span>
            </div>
            {syncRemainingToday <= 0 && <p className="form-error">今日手动同步次数已用完。</p>}
            <div className="sync-preference-actions">
              <button
                className="icon-text-button"
                onClick={() => void pushObjectPreferences()}
                disabled={syncing || Boolean(preferenceSyncing)}
              >
                {preferenceSyncing === "push" ? <LoaderCircle size={16} className="spin-icon" /> : <RefreshCcw size={16} />}
                {preferenceSyncing === "push" ? "上传中" : "上传本机收纳信息"}
              </button>
              <button
                className="icon-text-button"
                onClick={() => void pullObjectPreferences()}
                disabled={syncing || Boolean(preferenceSyncing)}
              >
                {preferenceSyncing === "pull" ? <LoaderCircle size={16} className="spin-icon" /> : <Download size={16} />}
                {preferenceSyncing === "pull" ? "拉取中" : "拉取服务器收纳信息"}
              </button>
            </div>
            <div className="confirm-dialog-actions">
              <button className="text-button" onClick={() => setShowSyncConfirm(false)} disabled={syncing || Boolean(preferenceSyncing)}>
                取消
              </button>
              <button className="primary-button" onClick={manualSync} disabled={syncing || Boolean(preferenceSyncing) || syncRemainingToday <= 0}>
                {syncing ? <LoaderCircle size={18} className="spin-icon" /> : <RefreshCcw size={18} />}
                {syncing ? "同步中" : "同步对象"}
              </button>
            </div>
          </section>
        </div>
      )}
      {showAutoCategoryDialog && (
        <div className="modal-backdrop" role="presentation" onMouseDown={closeAutoCategoryDialog}>
          <section
            className="confirm-dialog auto-category-dialog"
            role="dialog"
            aria-modal="true"
            aria-labelledby="auto-category-title"
            onMouseDown={(event) => event.stopPropagation()}
          >
            <div className="confirm-dialog-header">
              <Sparkles size={20} />
              <h3 id="auto-category-title">AI分类</h3>
            </div>
            <label className="dialog-field">
              <span>分类名</span>
              <input
                value={autoCategoryName}
                onChange={(event) => setAutoCategoryName(event.target.value)}
                maxLength={32}
                disabled={autoCategorizing}
                aria-label="自动分类名"
              />
            </label>
            <label className="dialog-field">
              <span>分类要求</span>
              <textarea
                value={autoCategoryRequirement}
                onChange={(event) => setAutoCategoryRequirement(event.target.value.slice(0, 50))}
                maxLength={50}
                rows={3}
                disabled={autoCategorizing}
                aria-label="自动分类要求"
              />
            </label>
            <div className="sync-confirm-stats auto-category-stats">
              <span>预计消耗 <strong>{autoCategoryCostDiamonds}</strong> 钻石</span>
              <span>对象 <strong>{autoCategoryEvaluatedCount}</strong> 个</span>
              <span>当前 <strong>{user.diamonds}</strong> 钻石</span>
            </div>
            {user.diamonds < autoCategoryCostDiamonds && <p className="form-error">钻石不足，无法使用 AI 分类。</p>}
            {autoCategoryError && <p className="form-error">{autoCategoryError}</p>}
            <div className="confirm-dialog-actions">
              <button className="text-button" onClick={closeAutoCategoryDialog} disabled={autoCategorizing}>
                取消
              </button>
              <button
                className="primary-button"
                onClick={() => void submitAutoCategory()}
                disabled={autoCategorizing || user.diamonds < autoCategoryCostDiamonds}
              >
                {autoCategorizing ? <LoaderCircle size={18} className="spin-icon" /> : <Sparkles size={18} />}
                {autoCategorizing ? "分类中" : "开始分类"}
              </button>
            </div>
          </section>
        </div>
      )}
      {showBulkDestroyConfirm && (
        <div className="modal-backdrop" role="presentation" onMouseDown={cancelBulkDestroyObjects}>
          <section
            className="confirm-dialog destroy-confirm-dialog"
            role="dialog"
            aria-modal="true"
            aria-labelledby="bulk-destroy-confirm-title"
            onMouseDown={(event) => event.stopPropagation()}
          >
            <div className="confirm-dialog-header danger">
              <Trash2 size={20} />
              <h3 id="bulk-destroy-confirm-title">批量删除对象</h3>
            </div>
            <p>
              将从你的对象库移除 {selectedDestroyableObjects.length} 个对象。删除后需要重新发现才能再次使用，已记录配方和全局对象不会被删除。
            </p>
            <div className="bulk-object-preview" aria-label="将删除的对象">
              {selectedDestroyableObjects.slice(0, 10).map((object) => (
                <span key={object.id}>
                  {object.emoji} {object.name}
                </span>
              ))}
              {selectedDestroyableObjects.length > 10 && <span>另 {selectedDestroyableObjects.length - 10} 个</span>}
            </div>
            {bulkDestroyError && <p className="form-error">{bulkDestroyError}</p>}
            <div className="confirm-dialog-actions">
              <button className="text-button" onClick={cancelBulkDestroyObjects} disabled={bulkDestroying}>
                取消
              </button>
              <button className="danger-button" onClick={confirmBulkDestroyObjects} disabled={bulkDestroying || !selectedDestroyableObjects.length}>
                {bulkDestroying ? <LoaderCircle size={18} className="spin-icon" /> : <Trash2 size={18} />}
                {bulkDestroying ? "删除中" : "确认删除"}
              </button>
            </div>
          </section>
        </div>
      )}
      {destroyTarget && (
        <div className="modal-backdrop" role="presentation" onMouseDown={cancelDestroyObject}>
          <section
            className="confirm-dialog destroy-confirm-dialog"
            role="dialog"
            aria-modal="true"
            aria-labelledby="destroy-confirm-title"
            onMouseDown={(event) => event.stopPropagation()}
          >
            <div className="confirm-dialog-header danger">
              <Trash2 size={20} />
              <h3 id="destroy-confirm-title">销毁对象</h3>
            </div>
            <p>
              将从你的对象库移除 {destroyTarget.emoji} {destroyTarget.name}。这不会删除已记录配方或全局对象，但销毁后需要重新发现才能再次使用它。
            </p>
            {destroyError && <p className="form-error">{destroyError}</p>}
            <div className="confirm-dialog-actions">
              <button className="text-button" onClick={cancelDestroyObject} disabled={destroying}>
                取消
              </button>
              <button className="danger-button" onClick={confirmDestroyObject} disabled={destroying}>
                {destroying ? <LoaderCircle size={18} className="spin-icon" /> : <Trash2 size={18} />}
                {destroying ? "销毁中" : "确认销毁"}
              </button>
            </div>
          </section>
        </div>
      )}
    </section>
  );
}

function CategoryTabBar({
  tabs,
  categories,
  activeTab,
  onSelect,
  onMove
}: {
  tabs: CategoryTabId[];
  categories: ObjectCategory[];
  activeTab: CategoryTabId;
  onSelect: (tabId: CategoryTabId) => void;
  onMove: (draggedTabId: CategoryTabId, targetTabId: CategoryTabId) => void;
}) {
  const categoryNameById = useMemo(() => new Map(categories.map((category) => [category.id, category.name])), [categories]);
  const normalizedTabs = useMemo(() => normalizeCategoryTabOrder(tabs, categories), [categories, tabs]);

  function tabLabel(tabId: CategoryTabId): string {
    if (tabId === "all") return "全部";
    if (tabId === "first_craft") return "我的首发";
    if (tabId === "none") return "未分类";
    return categoryNameById.get(Number(tabId.slice("category:".length))) ?? "分类";
  }

  return (
    <div className="category-tab-bar" role="tablist" aria-label="对象分类">
      {normalizedTabs.map((tabId) => (
        <button
          key={tabId}
          className={activeTab === tabId ? "category-tab active" : "category-tab"}
          draggable
          onClick={() => onSelect(tabId)}
          onDragStart={(event) => {
            event.dataTransfer.effectAllowed = "move";
            event.dataTransfer.setData("text/herocraft-category-tab", tabId);
          }}
          onDragOver={(event) => {
            if (event.dataTransfer.types.includes("text/herocraft-category-tab")) {
              event.preventDefault();
              event.dataTransfer.dropEffect = "move";
            }
          }}
          onDrop={(event) => {
            const draggedTabId = event.dataTransfer.getData("text/herocraft-category-tab") as CategoryTabId;
            if (draggedTabId) {
              event.preventDefault();
              onMove(draggedTabId, tabId);
            }
          }}
          role="tab"
          aria-selected={activeTab === tabId}
          title="拖动调整分类 tab 顺序"
        >
          {tabLabel(tabId)}
        </button>
      ))}
    </div>
  );
}
