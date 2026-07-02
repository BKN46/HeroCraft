import { ChevronRight, Star, Trash2 } from "lucide-react";
import { type CSSProperties, type DragEvent, type MouseEvent as ReactMouseEvent, type PointerEvent as ReactPointerEvent, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { api, isAbortError, type ApiRequestOptions } from "../../api";
import { objectBanLabel, type ObjectDisplayItem, type ObjectSortMode } from "../../gameRules";
import { COMPACT_OBJECT_CARD_HEIGHT, COMPACT_OBJECT_GRID_MIN_WIDTH, EmptyState, LONG_PRESS_DETAIL_MS, LONG_PRESS_MOVE_TOLERANCE, LoadingState, OBJECT_GRID_GAP, PROTECTED_INITIAL_OBJECT_NAMES, STANDARD_OBJECT_CARD_HEIGHT, STANDARD_OBJECT_GRID_MIN_WIDTH, VIRTUAL_LIST_THRESHOLD, cacheCraftSourcesForObject, craftOperationSymbol, errorText, hasCraftSources, objectDictionaryGroup, objectTitle, setsEqual, type ObjectViewMode, typeLabels } from "../../shared/common";
import type { GameObject, ObjectCategory, ObjectDetail as ObjectDetailData } from "../../types";

export function ObjectGrid({
  objects,
  items: displayItems,
  favoriteIds,
  onPick,
  onDetail,
  onDragStart,
  onToggleFavorite,
  highlightId,
  viewMode,
  sortMode,
  resetKey,
  cardScale,
  mobileLongPressEnabled,
  onLongPressDetail,
  selectionMode,
  selectedIds,
  onToggleSelection,
  reorderMode = false,
  onReorderObject,
  onToggleGroup,
  onToggleGroupSelection
}: {
  objects: GameObject[];
  items?: ObjectDisplayItem[];
  favoriteIds: Set<number>;
  onPick: (object: GameObject) => void;
  onDetail: (object: GameObject) => void;
  onDragStart: (event: DragEvent, object: GameObject) => void;
  onToggleFavorite: (object: GameObject) => void;
  highlightId?: number | null;
  viewMode: ObjectViewMode;
  sortMode: ObjectSortMode;
  resetKey: string;
  cardScale: number;
  mobileLongPressEnabled: boolean;
  onLongPressDetail: (object: GameObject) => void;
  selectionMode: boolean;
  selectedIds: Set<number>;
  onToggleSelection: (object: GameObject) => void;
  reorderMode?: boolean;
  onReorderObject?: (draggedId: number, targetId: number) => void;
  onToggleGroup?: (groupId: string) => void;
  onToggleGroupSelection?: (group: ObjectDisplayItem & { kind: "group" }) => void;
}) {
  type ObjectGridItem =
    | { kind: "group"; id: string; label: string }
    | { kind: "object"; object: GameObject; grouped: boolean }
    | { kind: "group-card"; item: ObjectDisplayItem & { kind: "group" } };
  const containerRef = useRef<HTMLDivElement | null>(null);
  const [scrollTop, setScrollTop] = useState(0);
  const [viewport, setViewport] = useState({ width: 0, height: 520 });
  const cardHeight = Math.round((viewMode === "compact" ? COMPACT_OBJECT_CARD_HEIGHT : STANDARD_OBJECT_CARD_HEIGHT) * cardScale);
  const minWidth = Math.round((viewMode === "compact" ? COMPACT_OBJECT_GRID_MIN_WIDTH : STANDARD_OBJECT_GRID_MIN_WIDTH) * cardScale);
  const gridClassName = viewMode === "compact" ? "object-grid compact" : "object-grid";
  const virtualClassName = viewMode === "compact" ? "object-virtual-list compact" : "object-virtual-list";
  const gridStyle = {
    "--object-card-scale": String(cardScale),
    "--object-card-min": `${minWidth}px`,
    "--object-card-height": `${cardHeight}px`
  } as CSSProperties;
  const showDictionaryGroups = sortMode === "dictionary";
  const items = useMemo<ObjectGridItem[]>(() => {
    if (displayItems) {
      return displayItems.map((item) =>
        item.kind === "group"
          ? { kind: "group-card", item }
          : { kind: "object", object: item.object, grouped: item.grouped }
      );
    }
    if (!showDictionaryGroups) return objects.map((object) => ({ kind: "object", object, grouped: false }));
    let currentGroup = "";
    const nextItems: ObjectGridItem[] = [];
    for (const object of objects) {
      const group = objectDictionaryGroup(object.name);
      if (group !== currentGroup) {
        currentGroup = group;
        nextItems.push({ kind: "group", id: `${group}-${object.id}`, label: group });
      }
      nextItems.push({ kind: "object", object, grouped: false });
    }
    return nextItems;
  }, [displayItems, objects, showDictionaryGroups]);
  const virtualized = objects.length >= VIRTUAL_LIST_THRESHOLD && !reorderMode;

  useEffect(() => {
    if (!virtualized) return;
    const node = containerRef.current;
    if (!node) return;
    const update = () => {
      const rect = node.getBoundingClientRect();
      const nextViewport = {
        width: Math.round(rect.width || node.clientWidth),
        height: Math.round(rect.height || node.clientHeight) || 520
      };
      setViewport((current) =>
        current.width === nextViewport.width && current.height === nextViewport.height ? current : nextViewport
      );
    };
    update();
    if (typeof ResizeObserver === "undefined") {
      window.addEventListener("resize", update);
      return () => window.removeEventListener("resize", update);
    }
    const observer = new ResizeObserver(update);
    observer.observe(node);
    return () => observer.disconnect();
  }, [sortMode, viewMode, cardScale, virtualized]);

  useLayoutEffect(() => {
    setScrollTop(0);
    if (containerRef.current) containerRef.current.scrollTop = 0;
  }, [resetKey]);

  const rowStride = cardHeight + OBJECT_GRID_GAP;
  const columns = Math.max(1, Math.floor((Math.max(viewport.width, minWidth) + OBJECT_GRID_GAP) / (minWidth + OBJECT_GRID_GAP)));
  const totalRows = Math.ceil(items.length / columns);
  const totalHeight = Math.max(cardHeight, totalRows * rowStride - OBJECT_GRID_GAP);

  useLayoutEffect(() => {
    if (!virtualized) return;
    const node = containerRef.current;
    if (!node) return;
    const maxScrollTop = Math.max(0, totalHeight - viewport.height);
    const nextScrollTop = Math.min(node.scrollTop, maxScrollTop);
    if (node.scrollTop !== nextScrollTop) node.scrollTop = nextScrollTop;
    setScrollTop((current) => (current === nextScrollTop ? current : nextScrollTop));
  }, [totalHeight, viewport.height, virtualized]);

  if (!objects.length) {
    return <EmptyState text="没有匹配对象" />;
  }

  if (virtualized) {
    const startRow = Math.max(0, Math.floor(scrollTop / rowStride) - 2);
    const visibleRows = Math.ceil(viewport.height / rowStride) + 4;
    const endRow = Math.min(totalRows, startRow + visibleRows);
    const visibleItems = items.slice(startRow * columns, endRow * columns);

    return (
      <div className={virtualClassName} ref={containerRef} onScroll={(event) => setScrollTop(event.currentTarget.scrollTop)}>
        <div className="object-virtual-spacer" style={{ height: totalHeight }}>
          <div
            className={`${gridClassName} virtual`}
            style={{
              ...gridStyle,
              gridTemplateColumns: `repeat(${columns}, minmax(0, 1fr))`,
              transform: `translateY(${startRow * rowStride}px)`
            }}
          >
            {visibleItems.map((item) =>
              item.kind === "group" ? (
                <ObjectGroupMarker key={item.id} label={item.label} />
              ) : item.kind === "group-card" ? (
                <ObjectGroupCard
                  key={item.item.group.id}
                  item={item.item}
                  selectedIds={selectedIds}
                  selectionMode={selectionMode}
                  viewMode={viewMode}
                  onToggleGroup={onToggleGroup}
                  onToggleGroupSelection={onToggleGroupSelection}
                />
              ) : (
                <ObjectCard
                  key={item.object.id}
                  object={item.object}
                  onPick={onPick}
                  onDetail={onDetail}
                  onDragStart={onDragStart}
                  onToggleFavorite={onToggleFavorite}
                  favorite={favoriteIds.has(item.object.id)}
                  highlighted={highlightId === item.object.id}
                  viewMode={viewMode}
                  className={item.grouped ? "group-member-card" : ""}
                  selectionMode={selectionMode}
                  selected={selectedIds.has(item.object.id)}
                  onToggleSelection={onToggleSelection}
                  longPressEnabled={mobileLongPressEnabled}
                  onLongPressDetail={onLongPressDetail}
                  reorderMode={reorderMode}
                  onReorderObject={onReorderObject}
                />
              )
            )}
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className={gridClassName} style={gridStyle}>
      {items.map((item) =>
        item.kind === "group" ? (
          <ObjectGroupMarker key={item.id} label={item.label} />
        ) : item.kind === "group-card" ? (
          <ObjectGroupCard
            key={item.item.group.id}
            item={item.item}
            selectedIds={selectedIds}
            selectionMode={selectionMode}
            viewMode={viewMode}
            onToggleGroup={onToggleGroup}
            onToggleGroupSelection={onToggleGroupSelection}
          />
        ) : (
          <ObjectCard
            key={item.object.id}
            object={item.object}
            onPick={onPick}
            onDetail={onDetail}
            onDragStart={onDragStart}
            onToggleFavorite={onToggleFavorite}
            favorite={favoriteIds.has(item.object.id)}
            highlighted={highlightId === item.object.id}
            viewMode={viewMode}
            className={item.grouped ? "group-member-card" : ""}
            selectionMode={selectionMode}
            selected={selectedIds.has(item.object.id)}
            onToggleSelection={onToggleSelection}
            longPressEnabled={mobileLongPressEnabled}
            onLongPressDetail={onLongPressDetail}
            reorderMode={reorderMode}
            onReorderObject={onReorderObject}
          />
        )
      )}
    </div>
  );
}

function ObjectGroupMarker({ label }: { label: string }) {
  return <div className="object-group-marker">{label}</div>;
}

function ObjectGroupCard({
  item,
  selectedIds,
  selectionMode,
  viewMode,
  onToggleGroup,
  onToggleGroupSelection
}: {
  item: ObjectDisplayItem & { kind: "group" };
  selectedIds: Set<number>;
  selectionMode: boolean;
  viewMode: ObjectViewMode;
  onToggleGroup?: (groupId: string) => void;
  onToggleGroupSelection?: (group: ObjectDisplayItem & { kind: "group" }) => void;
}) {
  const selected = item.objects.every((object) => selectedIds.has(object.id));
  const partial = !selected && item.objects.some((object) => selectedIds.has(object.id));
  const compact = viewMode === "compact";

  function activate() {
    if (selectionMode) {
      onToggleGroupSelection?.(item);
      return;
    }
    onToggleGroup?.(item.group.id);
  }

  return (
    <article
      className={[
        "object-card object-group-card",
        compact ? "compact" : "",
        item.expanded ? "expanded" : "",
        selectionMode ? "selectable" : "",
        selected ? "selected" : "",
        partial ? "partial-selected" : ""
      ]
        .filter(Boolean)
        .join(" ")}
    >
      {selectionMode && (
        <span
          className={[
            "object-select-indicator",
            selected ? "active" : "",
            partial ? "partial" : ""
          ]
            .filter(Boolean)
            .join(" ")}
          aria-hidden="true"
        >
          {selected ? "✓" : partial ? "−" : ""}
        </span>
      )}
      <button
        className="object-main object-group-main"
        onClick={activate}
        title={selectionMode ? `${selected ? "取消选择" : "选择"}收纳组：${item.representative.name}` : `${item.expanded ? "收起" : "展开"}收纳组：${item.representative.name}`}
        aria-label={selectionMode ? `${selected ? "取消选择" : "选择"}收纳组：${item.representative.name}` : `${item.expanded ? "收起" : "展开"}收纳组：${item.representative.name}`}
        aria-expanded={selectionMode ? undefined : item.expanded}
      >
        <span>{item.representative.emoji}</span>
        <strong>{item.representative.name}</strong>
        {!compact && <small>{item.objects.length} 个同类项</small>}
      </button>
      <button className="object-group-fold" onClick={activate} title={item.expanded ? "收起同类项" : "展开同类项"} aria-label={item.expanded ? "收起同类项" : "展开同类项"}>
        <span>{item.objects.length}</span>
      </button>
    </article>
  );
}


export function ObjectCard({
  object,
  onPick,
  onDetail,
  onDragStart,
  onToggleFavorite,
  favorite,
  highlighted,
  viewMode,
  selectionMode,
  selected,
  onToggleSelection,
  longPressEnabled,
  onLongPressDetail,
  favoriteEnabled = true,
  draggable = true,
  className = "",
  metaText,
  reorderMode = false,
  onReorderObject
}: {
  object: GameObject;
  onPick: (object: GameObject) => void;
  onDetail: (object: GameObject) => void;
  onDragStart: (event: DragEvent, object: GameObject) => void;
  onToggleFavorite: (object: GameObject) => void;
  favorite: boolean;
  highlighted: boolean;
  viewMode: ObjectViewMode;
  selectionMode: boolean;
  selected: boolean;
  onToggleSelection: (object: GameObject) => void;
  longPressEnabled: boolean;
  onLongPressDetail: (object: GameObject) => void;
  favoriteEnabled?: boolean;
  draggable?: boolean;
  className?: string;
  metaText?: string;
  reorderMode?: boolean;
  onReorderObject?: (draggedId: number, targetId: number) => void;
}) {
  const compact = viewMode === "compact";
  const longPressTimerRef = useRef<number | null>(null);
  const longPressStartRef = useRef<{ x: number; y: number } | null>(null);
  const longPressTriggeredRef = useRef(false);

  function clearLongPressTimer() {
    if (longPressTimerRef.current !== null) {
      window.clearTimeout(longPressTimerRef.current);
      longPressTimerRef.current = null;
    }
  }

  function beginLongPress(event: ReactPointerEvent<HTMLButtonElement>) {
    if (!longPressEnabled || selectionMode || event.pointerType === "mouse") return;
    clearLongPressTimer();
    longPressTriggeredRef.current = false;
    longPressStartRef.current = { x: event.clientX, y: event.clientY };
    longPressTimerRef.current = window.setTimeout(() => {
      longPressTimerRef.current = null;
      longPressTriggeredRef.current = true;
      onLongPressDetail(object);
    }, LONG_PRESS_DETAIL_MS);
  }

  function moveLongPress(event: ReactPointerEvent<HTMLButtonElement>) {
    if (!longPressStartRef.current || longPressTimerRef.current === null) return;
    const deltaX = event.clientX - longPressStartRef.current.x;
    const deltaY = event.clientY - longPressStartRef.current.y;
    if (Math.hypot(deltaX, deltaY) > LONG_PRESS_MOVE_TOLERANCE) clearLongPressTimer();
  }

  function endLongPress() {
    clearLongPressTimer();
    longPressStartRef.current = null;
  }

  function onMainClick(event: ReactMouseEvent<HTMLButtonElement>) {
    if (longPressTriggeredRef.current) {
      event.preventDefault();
      event.stopPropagation();
      longPressTriggeredRef.current = false;
      return;
    }
    if (selectionMode) {
      onToggleSelection(object);
      return;
    }
    if (!compact) {
      onDetail(object);
      return;
    }
    onPick(object);
    onDetail(object);
  }

  return (
    <article
      className={[
        `object-card type-${object.type}`,
        compact ? "compact" : "",
        highlighted ? "new-object" : "",
        selectionMode ? "selectable" : "",
        selected ? "selected" : "",
        object.is_banned ? "banned" : "",
        className
      ]
        .filter(Boolean)
        .join(" ")}
      draggable={draggable && !selectionMode && (reorderMode || !object.is_banned)}
      onDragStart={(event) => {
        if (!draggable) {
          event.preventDefault();
          return;
        }
        if (reorderMode) {
          event.dataTransfer.effectAllowed = "move";
          event.dataTransfer.setData("text/herocraft-reorder-object", String(object.id));
          return;
        }
        onDragStart(event, object);
      }}
      onDragOver={
        reorderMode
          ? (event) => {
              if (event.dataTransfer.types.includes("text/herocraft-reorder-object")) {
                event.preventDefault();
                event.dataTransfer.dropEffect = "move";
              }
            }
          : undefined
      }
      onDrop={
        reorderMode
          ? (event) => {
              const draggedId = Number(event.dataTransfer.getData("text/herocraft-reorder-object"));
              if (draggedId > 0) {
                event.preventDefault();
                onReorderObject?.(draggedId, object.id);
              }
            }
          : undefined
      }
    >
      {selectionMode ? (
        <span className={selected ? "object-select-indicator active" : "object-select-indicator"} aria-hidden="true">
          {selected ? "✓" : ""}
        </span>
      ) : favoriteEnabled ? (
        <button
          className={favorite ? "object-favorite-button active" : "object-favorite-button"}
          onClick={(event) => {
            event.stopPropagation();
            onToggleFavorite(object);
          }}
          onDragStart={(event) => event.preventDefault()}
          title={favorite ? "取消收藏" : "收藏对象"}
          aria-label={favorite ? `取消收藏 ${object.name}` : `收藏 ${object.name}`}
          aria-pressed={favorite}
        >
          <Star size={compact ? 12 : 15} />
        </button>
      ) : null}
      <button
        className="object-main"
        onClick={onMainClick}
        onPointerDown={beginLongPress}
        onPointerMove={moveLongPress}
        onPointerUp={endLongPress}
        onPointerCancel={endLongPress}
        onPointerLeave={endLongPress}
        title={
          selectionMode
            ? selected
              ? `取消选择：${object.name}`
              : `选择：${object.name}`
            : compact
              ? `${object.name}，点击放入槽位并查看详情`
              : object.name
        }
        aria-label={
          selectionMode
            ? selected
              ? `取消选择：${object.name}`
              : `选择：${object.name}`
            : compact
              ? `放入槽位并查看详情：${object.name}`
              : `查看详情：${object.name}`
        }
        aria-pressed={selectionMode ? selected : undefined}
      >
        <span>{object.emoji}</span>
        <strong>{object.name}</strong>
        {!compact && <small>{object.is_banned ? "已封禁" : (metaText ?? typeLabels[object.type])}</small>}
      </button>
      {!compact && !selectionMode && (
        <button className="pick-button" onClick={() => onPick(object)} disabled={object.is_banned} title={object.is_banned ? "对象已封禁" : "放入槽位"} aria-label={object.is_banned ? "对象已封禁，无法放入槽位" : "放入槽位"}>
          +
        </button>
      )}
    </article>
  );
}

export function ObjectDetail({
  object,
  categories,
  titleId,
  loading,
  error,
  onDestroy,
  onObjectChanged,
  onCategoryDeleted,
  onCategoriesChanged,
  onCategoriesRefresh,
  onToast
}: {
  object: GameObject | ObjectDetailData;
  categories: ObjectCategory[];
  titleId?: string;
  loading: boolean;
  error: string;
  onDestroy?: (object: GameObject) => void;
  onObjectChanged: (object: GameObject) => void;
  onCategoryDeleted: (categoryId: number) => void;
  onCategoriesChanged: (categories: ObjectCategory[]) => void;
  onCategoriesRefresh: (options?: ApiRequestOptions) => Promise<void>;
  onToast: (message: string) => void;
}) {
  const craftSources = hasCraftSources(object) ? object.craft_sources : [];
  const destroyProtected = object.type === "element" && PROTECTED_INITIAL_OBJECT_NAMES.has(object.name);
  const [expandedKeys, setExpandedKeys] = useState<Set<string>>(() => new Set());
  const [sourceCache, setSourceCache] = useState<Record<number, ObjectDetailData>>({});
  const [loadingIds, setLoadingIds] = useState<Set<number>>(() => new Set());
  const [sourceErrors, setSourceErrors] = useState<Record<number, string>>({});

  useEffect(() => {
    setExpandedKeys(new Set());
    setSourceCache({});
    setLoadingIds(new Set());
    setSourceErrors({});
  }, [object.id]);

  function toggleCraftSourceNode(nodeKey: string, ingredient: GameObject, path: number[]) {
    if (path.includes(ingredient.id)) return;
    const shouldExpand = !expandedKeys.has(nodeKey);
    setExpandedKeys((current) => {
      const next = new Set(current);
      if (next.has(nodeKey)) {
        next.delete(nodeKey);
      } else {
        next.add(nodeKey);
      }
      return next;
    });
    if (shouldExpand && !sourceCache[ingredient.id] && !loadingIds.has(ingredient.id)) {
      void loadCraftSourceDetail(ingredient.id);
    }
  }

  async function loadCraftSourceDetail(objectId: number) {
    setLoadingIds((current) => new Set(current).add(objectId));
    setSourceErrors((current) => {
      const next = { ...current };
      delete next[objectId];
      return next;
    });
    try {
      const response = await api.objectDetail(objectId);
      setSourceCache((current) => ({ ...current, [objectId]: response }));
      void cacheCraftSourcesForObject(response).catch(() => {
        // Local recipe preview is optional.
      });
    } catch (err) {
      setSourceErrors((current) => ({ ...current, [objectId]: errorText(err) }));
    } finally {
      setLoadingIds((current) => {
        const next = new Set(current);
        next.delete(objectId);
        return next;
      });
    }
  }

  return (
    <div className="object-detail">
      <div className="detail-title">
        <span>{object.emoji}</span>
        <div>
          <h3 id={titleId}>{object.name}</h3>
          <p>{typeLabels[object.type]}</p>
        </div>
      </div>
      {object.is_banned && <p className="form-error">{objectBanLabel(object)}</p>}
      {object.description && <p>{object.description}</p>}
      {object.character_summary && <p>{object.character_summary}</p>}
      {object.background && <p>背景：{object.background}</p>}
      {object.specialty && <p>特长：{object.specialty}</p>}
      {object.weakness && <p>弱点：{object.weakness}</p>}
      <p className="muted">首发：{object.first_discoverer_nickname ?? "系统"}</p>
      <section className="craft-sources">
        <h4>已知合成来源</h4>
        {loading && <LoadingState label="读取合成来源" />}
        {error && <p className="form-error">{error}</p>}
        {!loading && !error && !craftSources.length && <p className="muted">暂无已知合成来源</p>}
        {!loading && !error && (
          <CraftSourceTree
            sources={craftSources}
            path={[object.id]}
            expandedKeys={expandedKeys}
            sourceCache={sourceCache}
            loadingIds={loadingIds}
            sourceErrors={sourceErrors}
            onToggle={toggleCraftSourceNode}
          />
        )}
      </section>
      <ObjectCategoryEditor
        object={object}
        categories={categories}
        onObjectChanged={onObjectChanged}
        onCategoryDeleted={onCategoryDeleted}
        onCategoriesChanged={onCategoriesChanged}
        onCategoriesRefresh={onCategoriesRefresh}
        onToast={onToast}
      />
      {onDestroy && (
        <div className="object-detail-actions">
          <button
            className="danger-button subtle"
            onClick={() => onDestroy(object)}
            disabled={destroyProtected}
            title={destroyProtected ? "初始基础元素不可销毁" : "销毁对象"}
          >
            <Trash2 size={16} />
            {destroyProtected ? "初始元素不可销毁" : "销毁对象"}
          </button>
        </div>
      )}
    </div>
  );
}

function ObjectCategoryEditor({
  object,
  categories,
  onObjectChanged,
  onCategoryDeleted,
  onCategoriesChanged,
  onCategoriesRefresh,
  onToast
}: {
  object: GameObject | ObjectDetailData;
  categories: ObjectCategory[];
  onObjectChanged: (object: GameObject) => void;
  onCategoryDeleted: (categoryId: number) => void;
  onCategoriesChanged: (categories: ObjectCategory[]) => void;
  onCategoriesRefresh: (options?: ApiRequestOptions) => Promise<void>;
  onToast: (message: string) => void;
}) {
  const [selectedIds, setSelectedIds] = useState<Set<number>>(() => new Set(object.category_ids));
  const [newName, setNewName] = useState("");
  const [categoryToAdd, setCategoryToAdd] = useState<number | "">("");
  const [manageCategoryId, setManageCategoryId] = useState<number | "">("");
  const [renameName, setRenameName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const selectedCategories = categories.filter((category) => selectedIds.has(category.id));
  const availableCategories = categories.filter((category) => !selectedIds.has(category.id));
  const managedCategory = manageCategoryId === "" ? null : (categories.find((category) => category.id === manageCategoryId) ?? null);
  const dirty = categories.length > 0 && !setsEqual(selectedIds, new Set(object.category_ids));

  useEffect(() => {
    setSelectedIds(new Set(object.category_ids));
    setError("");
  }, [object.id, object.category_ids]);

  useEffect(() => {
    if (categoryToAdd !== "" && !availableCategories.some((category) => category.id === categoryToAdd)) {
      setCategoryToAdd("");
    }
  }, [availableCategories, categoryToAdd]);

  useEffect(() => {
    if (manageCategoryId !== "" && !categories.some((category) => category.id === manageCategoryId)) {
      setManageCategoryId("");
      setRenameName("");
    }
  }, [categories, manageCategoryId]);

  function addSelectedCategory() {
    if (categoryToAdd === "") return;
    setSelectedIds((current) => {
      const next = new Set(current);
      next.add(categoryToAdd);
      return next;
    });
    setCategoryToAdd("");
  }

  function removeSelectedCategory(categoryId: number) {
    setSelectedIds((current) => {
      const next = new Set(current);
      next.delete(categoryId);
      return next;
    });
  }

  async function saveAssignments(nextIds = [...selectedIds]) {
    setBusy(true);
    setError("");
    try {
      const updatedObject = await api.updateObjectCategories(object.id, nextIds);
      onObjectChanged(updatedObject);
      onToast("分类已更新");
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  async function createCategory() {
    const name = newName.trim();
    if (!name) return;
    setBusy(true);
    setError("");
    try {
      const category = await api.createObjectCategory(name);
      const nextCategories = [...categories, category].sort((left, right) => left.name.localeCompare(right.name, "zh-Hans-CN") || left.id - right.id);
      onCategoriesChanged(nextCategories);
      const nextIds = [...selectedIds, category.id];
      setSelectedIds(new Set(nextIds));
      setNewName("");
      setCategoryToAdd("");
      const updatedObject = await api.updateObjectCategories(object.id, nextIds);
      onObjectChanged(updatedObject);
      onToast("分类已创建");
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  async function renameCategory(categoryId: number) {
    const name = renameName.trim();
    if (!name) return;
    setBusy(true);
    setError("");
    try {
      const category = await api.renameObjectCategory(categoryId, name);
      onCategoriesChanged(
        categories
          .map((item) => (item.id === category.id ? category : item))
          .sort((left, right) => left.name.localeCompare(right.name, "zh-Hans-CN") || left.id - right.id)
      );
      setManageCategoryId(category.id);
      setRenameName(category.name);
      onToast("分类已重命名");
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  async function deleteCategory(categoryId: number) {
    setBusy(true);
    setError("");
    try {
      await api.deleteObjectCategory(categoryId);
      const nextCategories = categories.filter((category) => category.id !== categoryId);
      onCategoriesChanged(nextCategories);
      onCategoryDeleted(categoryId);
      const nextIds = [...selectedIds].filter((id) => id !== categoryId);
      setSelectedIds(new Set(nextIds));
      setManageCategoryId("");
      setRenameName("");
      if (object.category_ids.includes(categoryId)) {
        const updatedObject = await api.updateObjectCategories(object.id, nextIds);
        onObjectChanged(updatedObject);
      }
      await onCategoriesRefresh({ suppressRecoverableError: true });
      onToast("分类已删除");
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="object-category-editor">
      <div className="category-editor-heading">
        <h4>自定义分类</h4>
        {dirty && (
          <button className="primary-button compact-button" onClick={() => void saveAssignments()} disabled={busy}>
            保存
          </button>
        )}
      </div>
      <div className="category-chip-list">
        {selectedCategories.length ? (
          selectedCategories.map((category) => (
            <span key={category.id} className="category-chip">
              {category.name}
              <button
                type="button"
                onClick={() => removeSelectedCategory(category.id)}
                disabled={busy}
                title={`移除分类：${category.name}`}
                aria-label={`移除分类：${category.name}`}
              >
                ×
              </button>
            </span>
          ))
        ) : (
          <span className="muted-chip">未分类</span>
        )}
      </div>
      <div className="category-selector-row">
        <label>
          <span>选择分类</span>
          <select
            value={categoryToAdd === "" ? "" : String(categoryToAdd)}
            onChange={(event) => setCategoryToAdd(event.target.value ? Number(event.target.value) : "")}
            disabled={busy || !availableCategories.length}
          >
            <option value="">{availableCategories.length ? "选择分类" : "暂无可添加分类"}</option>
            {availableCategories.map((category) => (
              <option key={category.id} value={category.id}>
                {category.name}
              </option>
            ))}
          </select>
        </label>
        <button className="icon-text-button" onClick={addSelectedCategory} disabled={busy || categoryToAdd === ""}>
          添加
        </button>
      </div>
      <div className="category-create-row">
        <input
          value={newName}
          onChange={(event) => setNewName(event.target.value)}
          maxLength={32}
          placeholder="新分类名称"
          aria-label="新分类名称"
          disabled={busy}
        />
        <button className="icon-text-button" onClick={() => void createCategory()} disabled={busy || !newName.trim()}>
          创建
        </button>
      </div>
      {categories.length ? (
        <div className="category-manage-panel">
          <label className="category-manage-select">
            <span>管理分类</span>
            <select
              value={manageCategoryId === "" ? "" : String(manageCategoryId)}
              onChange={(event) => {
                const nextId = event.target.value ? Number(event.target.value) : "";
                const nextCategory = nextId === "" ? null : categories.find((category) => category.id === nextId);
                setManageCategoryId(nextId);
                setRenameName(nextCategory?.name ?? "");
              }}
              disabled={busy}
            >
              <option value="">选择一个已有分类</option>
              {categories.map((category) => (
                <option key={category.id} value={category.id}>
                  {category.name}
                </option>
              ))}
            </select>
          </label>
          {managedCategory && (
            <div className="category-manage-actions">
              <input
                value={renameName}
                onChange={(event) => setRenameName(event.target.value)}
                maxLength={32}
                aria-label={`重命名 ${managedCategory.name}`}
                disabled={busy}
              />
              <button
                className="icon-text-button"
                onClick={() => void renameCategory(managedCategory.id)}
                disabled={busy || !renameName.trim() || renameName.trim() === managedCategory.name}
              >
                保存改名
              </button>
              <button className="danger-button subtle" onClick={() => void deleteCategory(managedCategory.id)} disabled={busy}>
                删除分类
              </button>
            </div>
          )}
        </div>
      ) : (
        <p className="muted">还没有自定义分类</p>
      )}
      {error && <p className="form-error">{error}</p>}
    </section>
  );
}

function CraftSourceTree({
  sources,
  path,
  expandedKeys,
  sourceCache,
  loadingIds,
  sourceErrors,
  onToggle
}: {
  sources: ObjectDetailData["craft_sources"];
  path: number[];
  expandedKeys: Set<string>;
  sourceCache: Record<number, ObjectDetailData>;
  loadingIds: Set<number>;
  sourceErrors: Record<number, string>;
  onToggle: (nodeKey: string, ingredient: GameObject, path: number[]) => void;
}) {
  if (!sources.length) return null;

  return (
    <div className="craft-source-tree">
      {sources.map((source, index) => {
        const rowKey = `${path.join(".")}-${source.operation}-${source.ingredient_a.id}-${source.ingredient_b.id}-${index}`;
        return (
          <div className="craft-source-row" key={rowKey}>
            <div className="craft-source-line">
              <CraftSourceIngredientButton
                ingredient={source.ingredient_a}
                nodeKey={`${rowKey}-a`}
                path={path}
                expandedKeys={expandedKeys}
                onToggle={onToggle}
              />
              <strong>{craftOperationSymbol(source.operation)}</strong>
              <CraftSourceIngredientButton
                ingredient={source.ingredient_b}
                nodeKey={`${rowKey}-b`}
                path={path}
                expandedKeys={expandedKeys}
                onToggle={onToggle}
              />
            </div>
            <CraftSourceChildren
              ingredient={source.ingredient_a}
              nodeKey={`${rowKey}-a`}
              path={path}
              expandedKeys={expandedKeys}
              sourceCache={sourceCache}
              loadingIds={loadingIds}
              sourceErrors={sourceErrors}
              onToggle={onToggle}
            />
            <CraftSourceChildren
              ingredient={source.ingredient_b}
              nodeKey={`${rowKey}-b`}
              path={path}
              expandedKeys={expandedKeys}
              sourceCache={sourceCache}
              loadingIds={loadingIds}
              sourceErrors={sourceErrors}
              onToggle={onToggle}
            />
          </div>
        );
      })}
    </div>
  );
}

function CraftSourceIngredientButton({
  ingredient,
  nodeKey,
  path,
  expandedKeys,
  onToggle
}: {
  ingredient: GameObject;
  nodeKey: string;
  path: number[];
  expandedKeys: Set<string>;
  onToggle: (nodeKey: string, ingredient: GameObject, path: number[]) => void;
}) {
  const repeated = path.includes(ingredient.id);
  const expanded = expandedKeys.has(nodeKey);
  return (
    <button
      className={expanded ? "craft-source-object expanded" : "craft-source-object"}
      onClick={() => onToggle(nodeKey, ingredient, path)}
      disabled={repeated}
      title={repeated ? "已在上层展开" : expanded ? "收起来源" : "展开来源"}
      aria-expanded={expanded}
    >
      <ChevronRight size={14} />
      <span>{objectTitle(ingredient)}</span>
      {repeated && <small>已在上层</small>}
    </button>
  );
}

function CraftSourceChildren({
  ingredient,
  nodeKey,
  path,
  expandedKeys,
  sourceCache,
  loadingIds,
  sourceErrors,
  onToggle
}: {
  ingredient: GameObject;
  nodeKey: string;
  path: number[];
  expandedKeys: Set<string>;
  sourceCache: Record<number, ObjectDetailData>;
  loadingIds: Set<number>;
  sourceErrors: Record<number, string>;
  onToggle: (nodeKey: string, ingredient: GameObject, path: number[]) => void;
}) {
  if (!expandedKeys.has(nodeKey)) return null;
  const detail = sourceCache[ingredient.id];
  const nextPath = [...path, ingredient.id];

  return (
    <div className="craft-source-children">
      {loadingIds.has(ingredient.id) && <span className="craft-source-note">读取中...</span>}
      {sourceErrors[ingredient.id] && <span className="craft-source-note danger">{sourceErrors[ingredient.id]}</span>}
      {!loadingIds.has(ingredient.id) && !sourceErrors[ingredient.id] && detail && !detail.craft_sources.length && (
        <span className="craft-source-note">暂无已知合成来源</span>
      )}
      {!loadingIds.has(ingredient.id) && !sourceErrors[ingredient.id] && detail && detail.craft_sources.length > 0 && (
        <CraftSourceTree
          sources={detail.craft_sources}
          path={nextPath}
          expandedKeys={expandedKeys}
          sourceCache={sourceCache}
          loadingIds={loadingIds}
          sourceErrors={sourceErrors}
          onToggle={onToggle}
        />
      )}
    </div>
  );
}
