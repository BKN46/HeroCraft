import { Download, FlaskConical, ListChecks, LoaderCircle, RefreshCcw, Search, Trash2, X } from "lucide-react";
import { type CSSProperties, type DragEvent, type PointerEvent as ReactPointerEvent, type ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { api, type ApiRequestOptions } from "../../api";
import { cacheRecipe, deleteCachedObject, exportDiscovery, readCachedRecipe, readObjectFavorites, writeMeta, writeObjectFavorites } from "../../db";
import { filterObjects, isObjectUsable, objectBanLabel, sortObjects, type ObjectSortMode } from "../../gameRules";
import { DEFAULT_DETAIL_PANE_WIDTH, DEFAULT_FEATURE_PANE_WIDTH, DETAIL_PANE_WIDTH_STORAGE_KEY, EmptyState, FEATURE_PANE_WIDTH_STORAGE_KEY, LoadingState, MAX_DETAIL_PANE_WIDTH, MIN_DETAIL_PANE_WIDTH, MIN_FEATURE_PANE_WIDTH, OBJECT_SORT_STORAGE_KEY, OBJECT_VIEW_MODE_STORAGE_KEY, SEARCH_DEBOUNCE_MS, cacheCraftSourcesForObject, clamp, craftOperationLabel, craftOperationSymbol, errorText, initialObjectSortMode, initialObjectViewMode, initialStoredWidth, isProtectedInitialObject, objectSortOptions, objectViewModeOptions, ownedSlot, slotObject, slotTitle, type CraftSlotItem, type ObjectCategoryFilter, type ObjectViewMode, typeFilterTabs, useDebouncedValue } from "../../shared/common";
import type { CraftIngredientSource, CraftOperation, GameObject, ObjectCategory, ObjectDetail as ObjectDetailData, ObjectType, User } from "../../types";
import { ObjectDetail, ObjectGrid } from "../objects/ObjectLibrary";

export function CraftPanel({
  active,
  user,
  objects,
  objectCategories,
  onObjectsChanged,
  onObjectCategoriesChanged,
  onObjectCategoriesRefresh,
  onUserChanged,
  onLoadoutsRefresh,
  onToast,
  isNarrowViewport,
  objectCardScale,
  pendingPlazaSlot,
  onPendingPlazaSlotConsumed,
  sidePanel
}: {
  active: boolean;
  user: User;
  objects: GameObject[];
  objectCategories: ObjectCategory[];
  onObjectsChanged: (objects: GameObject[]) => Promise<void>;
  onObjectCategoriesChanged: (categories: ObjectCategory[]) => void;
  onObjectCategoriesRefresh: (options?: ApiRequestOptions) => Promise<void>;
  onUserChanged: () => Promise<void>;
  onLoadoutsRefresh: (options?: ApiRequestOptions) => Promise<void>;
  onToast: (message: string) => void;
  isNarrowViewport: boolean;
  objectCardScale: number;
  pendingPlazaSlot: CraftSlotItem | null;
  onPendingPlazaSlotConsumed: () => void;
  sidePanel?: ReactNode;
}) {
  const [slots, setSlots] = useState<[CraftSlotItem | null, CraftSlotItem | null]>([null, null]);
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<ObjectType | "all">("all");
  const [categoryFilter, setCategoryFilter] = useState<ObjectCategoryFilter>("all");
  const [sortMode, setSortMode] = useState<ObjectSortMode>(() => initialObjectSortMode());
  const [viewMode, setViewMode] = useState<ObjectViewMode>(() => initialObjectViewMode());
  const [craftOperation, setCraftOperation] = useState<CraftOperation>("add");
  const [busy, setBusy] = useState(false);
  const [syncing, setSyncing] = useState(false);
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
  const nextReplaceSlotRef = useRef<0 | 1>(0);
  const resizeStartRef = useRef<{ x: number; width: number; storageKey: string; min: number } | null>(null);
  const detailPaneWidthRef = useRef(detailPaneWidth);
  const featurePaneWidthRef = useRef(featurePaneWidth);
  const syncCountToday = user.sync_count_today;
  const syncRemainingToday = user.sync_remaining_today;
  const selectedBannedObject = slots.map(slotObject).find((item): item is GameObject => Boolean(item?.is_banned));
  const plazaSlotCount = slots.filter((slot) => slot?.source.kind === "plaza").length;
  const hasPlazaSlot = plazaSlotCount > 0;
  const craftDisabled = !slots[0] || !slots[1] || busy || user.stamina <= 0 || Boolean(selectedBannedObject);

  useEffect(() => {
    activeRef.current = active;
  }, [active]);

  useEffect(() => {
    objectsRef.current = objects;
  }, [objects]);

  useEffect(() => {
    if (!pendingPlazaSlot) return;
    setSlots(([first, second]) => {
      const next: [CraftSlotItem | null, CraftSlotItem | null] = [first, second];
      const replaceIndex = nextReplaceSlotRef.current;
      next[replaceIndex] = pendingPlazaSlot;
      nextReplaceSlotRef.current = replaceIndex === 0 ? 1 : 0;
      return next;
    });
    onPendingPlazaSlotConsumed();
    onToast(`已放入广场对象：${pendingPlazaSlot.object.emoji} ${pendingPlazaSlot.object.name}`);
  }, [onPendingPlazaSlotConsumed, onToast, pendingPlazaSlot]);

  useEffect(() => {
    if (categoryFilter === "all" || categoryFilter === "none") return;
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
      if (event.key === "Escape" && !syncing) setShowSyncConfirm(false);
    }
    window.addEventListener("keydown", handleKeydown);
    return () => window.removeEventListener("keydown", handleKeydown);
  }, [showSyncConfirm, syncing]);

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
    return sortObjects(filterObjects(objects, debouncedQuery, filter, categoryFilter), sortMode, favoriteIds);
  }, [objects, debouncedQuery, filter, categoryFilter, sortMode, favoriteIds]);
  const objectListResetKey = `${debouncedQuery}\n${filter}\n${categoryFilter}\n${sortMode}\n${viewMode}`;
  const selectedObjects = useMemo(
    () => objects.filter((object) => selectedObjectIds.has(object.id)),
    [objects, selectedObjectIds]
  );
  const selectedDestroyableObjects = useMemo(
    () => selectedObjects.filter((object) => !isProtectedInitialObject(object)),
    [selectedObjects]
  );

  async function openDetail(object: GameObject) {
    const requestId = detailRequestId.current + 1;
    detailRequestId.current = requestId;
    setDetail(object);
    setDetailLoading(true);
    setDetailError("");
    try {
      const response = await api.objectDetail(object.id);
      if (detailRequestId.current === requestId) {
        setDetail(response);
        void cacheCraftSourcesForObject(response).catch(() => {
          // Local recipe preview is a convenience; detail display should still work.
        });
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
      const response = await api.objectDetail(object.id);
      if (pressDetailRequestId.current === requestId) {
        setPressDetail(response);
        void cacheCraftSourcesForObject(response).catch(() => {
          // Local recipe preview is a convenience; detail display should still work.
        });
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
      await api.destroyObject(target.id);
      await applyDestroyedObjects([target]);
      await Promise.all([onUserChanged(), onLoadoutsRefresh()]);
      setDestroyTarget(null);
      onToast(`已销毁：${target.emoji} ${target.name}`);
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
    const failed: Array<{ object: GameObject; message: string }> = [];
    for (const target of targets) {
      try {
        await api.destroyObject(target.id);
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
        onToast(`已批量删除 ${destroyed.length} 个对象`);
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
    if (user.stamina <= 0) {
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
      if (plazaSlotCount > 1) {
        throw new Error("一次合成只能使用 1 个广场对象");
      }
      const ingredientIds: [number, number] = [first.object.id, second.object.id];
      const response = hasPlazaSlot
        ? await api.plazaCraft(
            [first, second].map((slot): CraftIngredientSource => ({
              object_id: slot.object.id,
              source: slot.source.kind,
              plaza_display_id: slot.source.kind === "plaza" ? slot.source.displayId : null
            })),
            craftOperation
          )
        : await api.craft(ingredientIds, craftOperation);
      if (response.success && response.result) {
        void cacheRecipe({
          operation: craftOperation,
          ingredientIds,
          success: true,
          result: response.result
        }).catch(() => onToast("本地公式缓存失败"));
        const merged = [...objectsRef.current.filter((item) => item.id !== response.result!.id), response.result];
        await onObjectsChanged(merged);
        await onUserChanged();
        void openDetail(response.result);
        setResultText(`${response.result.emoji} ${response.result.name}`);
        setResultKind("success");
        setManualResultActive(true);
        setLastNewObjectId(response.result.id);
        window.setTimeout(() => setLastNewObjectId(null), 2600);
        if (!activeRef.current) onToast(`合成完成：${response.result.emoji} ${response.result.name}`);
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
      const failureText = errorText(err);
      setResultText(failureText);
      setResultKind("failed");
      setManualResultActive(true);
      if (!activeRef.current) onToast(`合成失败：${failureText}`);
    } finally {
      setBusy(false);
    }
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
            <button
              className="craft-operator-button"
              onClick={toggleCraftOperation}
              title="切换加法/减法合成"
              aria-label={`当前为${craftOperationLabel(craftOperation)}，点击切换`}
            >
              {craftOperationSymbol(craftOperation)}
            </button>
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
              {busy ? `${craftActionLabel}中` : selectedBannedObject ? "对象封禁" : user.stamina <= 0 ? "体力不足" : craftActionLabel}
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
            <label className="sort-control category-filter-control">
              <span>分类</span>
              <select
                value={String(categoryFilter)}
                onChange={(event) => {
                  const value = event.target.value;
                  setCategoryFilter(value === "all" || value === "none" ? value : Number(value));
                }}
              >
                <option value="all">全部分类</option>
                <option value="none">未分类</option>
                {objectCategories.map((category) => (
                  <option key={category.id} value={category.id}>
                    {category.name}
                  </option>
                ))}
              </select>
            </label>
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
            <button className="icon-text-button" onClick={downloadExport} disabled={exporting}>
              <Download size={16} />
              {exporting ? "导出中" : "导出"}
            </button>
          </div>
          {selectionMode && bulkCategoryError && <p className="toolbar-error">{bulkCategoryError}</p>}
        </div>

        <ObjectGrid
          objects={filtered}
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
        <div className="modal-backdrop" role="presentation" onMouseDown={() => !syncing && setShowSyncConfirm(false)}>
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
            <p>手动同步会从服务器拉取你的已发现对象，并消耗今日同步次数。</p>
            <div className="sync-confirm-stats">
              <span>今日已用 <strong>{syncCountToday}</strong> 次</span>
              <span>剩余 <strong>{syncRemainingToday}</strong> 次</span>
            </div>
            {syncRemainingToday <= 0 && <p className="form-error">今日手动同步次数已用完。</p>}
            <div className="confirm-dialog-actions">
              <button className="text-button" onClick={() => setShowSyncConfirm(false)} disabled={syncing}>
                取消
              </button>
              <button className="primary-button" onClick={manualSync} disabled={syncing || syncRemainingToday <= 0}>
                {syncing ? <LoaderCircle size={18} className="spin-icon" /> : <RefreshCcw size={18} />}
                {syncing ? "同步中" : "确认同步"}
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
