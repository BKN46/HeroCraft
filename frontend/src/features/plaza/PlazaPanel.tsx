import { LoaderCircle, RefreshCcw, Save, Search, Trash2 } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { api, type ApiRequestOptions } from "../../api";
import { isObjectUsable } from "../../gameRules";
import { EmptyState, LoadingState, SEARCH_DEBOUNCE_MS, errorText, objectTitle, type CraftSlotItem, typeLabels, typeFilterTabs, useDebouncedValue } from "../../shared/common";
import type { GameObject, ObjectType, PlazaDisplay, PlazaSortMode, PlazaStatus, User } from "../../types";
import { ObjectCard } from "../objects/ObjectLibrary";

export function PlazaPanel({
  objects,
  user,
  onSetCraftSlot,
  onToast
}: {
  objects: GameObject[];
  user: User;
  onSetCraftSlot: (slot: CraftSlotItem) => void;
  onToast: (message: string) => void;
}) {
  const [status, setStatus] = useState<PlazaStatus | null>(null);
  const [items, setItems] = useState<PlazaDisplay[]>([]);
  const [total, setTotal] = useState(0);
  const [limit, setLimit] = useState(24);
  const [offset, setOffset] = useState(0);
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<ObjectType | "all">("all");
  const [sortMode, setSortMode] = useState<PlazaSortMode>("hot");
  const [selectedDisplayObjectId, setSelectedDisplayObjectId] = useState<number | "">("");
  const [displayPickerQuery, setDisplayPickerQuery] = useState("");
  const [displayPickerType, setDisplayPickerType] = useState<ObjectType | "all">("all");
  const [loadingStatus, setLoadingStatus] = useState(false);
  const [loadingList, setLoadingList] = useState(false);
  const [savingDisplay, setSavingDisplay] = useState(false);
  const [removingDisplayId, setRemovingDisplayId] = useState<number | null>(null);
  const [error, setError] = useState("");
  const debouncedQuery = useDebouncedValue(query, SEARCH_DEBOUNCE_MS);
  const displayOptions = useMemo(() => objects.filter(isObjectUsable), [objects]);
  const filteredDisplayOptions = useMemo(
    () =>
      displayOptions
        .filter((object) => displayPickerType === "all" || object.type === displayPickerType)
        .filter((object) => !displayPickerQuery.trim() || object.name.includes(displayPickerQuery.trim()))
        .slice(0, 24),
    [displayOptions, displayPickerQuery, displayPickerType]
  );
  const selectedDisplayObject = selectedDisplayObjectId === "" ? null : objects.find((object) => object.id === selectedDisplayObjectId) ?? null;
  const page = Math.floor(offset / limit);
  const pageCount = Math.max(1, Math.ceil(total / limit));

  async function loadStatus(options?: ApiRequestOptions) {
    setLoadingStatus(true);
    setError("");
    try {
      const response = await api.plazaStatus(options);
      setStatus(response);
      setSelectedDisplayObjectId(response.my_display?.object.id ?? "");
    } catch (err) {
      setError(errorText(err));
    } finally {
      setLoadingStatus(false);
    }
  }

  async function loadDisplays(nextOffset = offset, options?: ApiRequestOptions) {
    if (!status?.unlocked) return;
    setLoadingList(true);
    setError("");
    try {
      const params = new URLSearchParams();
      params.set("limit", String(limit));
      params.set("offset", String(nextOffset));
      params.set("sort", sortMode);
      if (debouncedQuery.trim()) params.set("query", debouncedQuery.trim());
      if (filter !== "all") params.set("type", filter);
      const response = await api.plazaDisplays(`?${params.toString()}`, options);
      setItems(response.items);
      setTotal(response.total);
      setLimit(response.limit);
      setOffset(response.offset);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setLoadingList(false);
    }
  }

  useEffect(() => {
    void loadStatus({ suppressRecoverableError: true });
  }, [user.id]);

  useEffect(() => {
    if (!status?.unlocked) return;
    void loadDisplays(0, { suppressRecoverableError: true });
  }, [debouncedQuery, filter, sortMode, status?.unlocked]);

  async function saveDisplay() {
    if (selectedDisplayObjectId === "") {
      onToast("请选择展示对象");
      return;
    }
    setSavingDisplay(true);
    setError("");
    try {
      const response = await api.setPlazaDisplay(selectedDisplayObjectId);
      setStatus(response);
      onToast("广场展示已更新");
      await loadDisplays(0, { suppressRecoverableError: true });
    } catch (err) {
      setError(errorText(err));
    } finally {
      setSavingDisplay(false);
    }
  }

  async function clearDisplay() {
    setSavingDisplay(true);
    setError("");
    try {
      const response = await api.clearPlazaDisplay();
      setStatus(response);
      setSelectedDisplayObjectId("");
      onToast("已清除广场展示");
      await loadDisplays(0, { suppressRecoverableError: true });
    } catch (err) {
      setError(errorText(err));
    } finally {
      setSavingDisplay(false);
    }
  }

  function pickPlazaDisplay(display: PlazaDisplay) {
    if (display.object.is_banned) {
      onToast("对象已封禁，无法放入合成台");
      return;
    }
    onSetCraftSlot({
      object: display.object,
      source: { kind: "plaza", displayId: display.id, ownerNickname: display.nickname }
    });
  }

  async function removePlazaDisplay(display: PlazaDisplay) {
    if (!window.confirm(`确认撤下 ${display.nickname} 的广场展示「${objectTitle(display.object)}」？`)) return;
    setRemovingDisplayId(display.id);
    setError("");
    try {
      await api.adminRemovePlazaDisplay(display.id);
      setItems((current) => current.filter((item) => item.id !== display.id));
      setTotal((current) => Math.max(0, current - 1));
      onToast("已撤下广场展示");
      await loadStatus({ suppressRecoverableError: true });
      await loadDisplays(offset, { suppressRecoverableError: true });
    } catch (err) {
      setError(errorText(err));
    } finally {
      setRemovingDisplayId(null);
    }
  }

  const remainingText = status ? `${status.remaining_today}/${status.daily_limit}` : "--";

  return (
    <section className="panel-column plaza-panel">
      <div className="section-heading">
        <h2>广场</h2>
        <button className="icon-text-button" onClick={() => void loadStatus()} disabled={loadingStatus}>
          {loadingStatus ? <LoaderCircle size={16} className="spin-icon" /> : <RefreshCcw size={16} />}
          刷新
        </button>
      </div>

      {error && <p className="form-error">{error}</p>}
      {!status && loadingStatus && <LoadingState label="读取广场状态" />}
      {status && !status.unlocked && (
        <section className="account-panel plaza-locked">
          <h3>广场尚未开放</h3>
          <p className="muted">已发现 {status.discovered_count} / {status.required_discoveries} 个对象。</p>
        </section>
      )}

      {status?.unlocked && (
        <>
          <section className="account-panel plaza-display-editor">
            <h3>我的展示</h3>
            <div className="plaza-status-row">
              <span>今日广场合成 {remainingText}</span>
              {status.my_display && <span>当前 {objectTitle(status.my_display.object)} · 热度 {status.my_display.hotness}</span>}
            </div>
            <div className="plaza-display-picker">
              <div className="plaza-picker-controls">
                <div className="search-box">
                  <Search size={16} />
                  <input
                    value={displayPickerQuery}
                    onChange={(event) => setDisplayPickerQuery(event.target.value)}
                    placeholder="搜索你的对象"
                    aria-label="搜索展示对象"
                    disabled={savingDisplay}
                  />
                  <button
                    className="search-clear-button"
                    onClick={() => setDisplayPickerQuery("")}
                    disabled={!displayPickerQuery || savingDisplay}
                    title="清空搜索"
                    aria-label="清空搜索"
                  >
                    <Trash2 size={15} />
                  </button>
                </div>
                <div className="segmented plaza-picker-tabs" role="tablist" aria-label="展示对象类型">
                  {typeFilterTabs.map((item) => (
                    <button
                      key={item.value}
                      className={displayPickerType === item.value ? "active" : ""}
                      onClick={() => setDisplayPickerType(item.value)}
                      disabled={savingDisplay}
                      role="tab"
                      aria-selected={displayPickerType === item.value}
                    >
                      {item.label}
                    </button>
                  ))}
                </div>
              </div>
              {selectedDisplayObject && (
                <div className="plaza-selected-display">
                  <span>待展示</span>
                  <strong>{objectTitle(selectedDisplayObject)}</strong>
                </div>
              )}
              {filteredDisplayOptions.length ? (
                <div className="plaza-grid plaza-picker-grid">
                  {filteredDisplayOptions.map((object) => (
                    <ObjectCard
                      key={object.id}
                      object={object}
                      onPick={() => setSelectedDisplayObjectId(object.id)}
                      onDetail={() => setSelectedDisplayObjectId(object.id)}
                      onDragStart={(event) => event.preventDefault()}
                      onToggleFavorite={() => undefined}
                      favorite={false}
                      highlighted={false}
                      viewMode="compact"
                      selectionMode={false}
                      selected={selectedDisplayObjectId === object.id}
                      onToggleSelection={() => setSelectedDisplayObjectId(object.id)}
                      longPressEnabled={false}
                      onLongPressDetail={() => undefined}
                      favoriteEnabled={false}
                      draggable={false}
                      className="plaza-picker-card"
                      metaText={selectedDisplayObjectId === object.id ? "已选择" : typeLabels[object.type]}
                    />
                  ))}
                </div>
              ) : (
                <EmptyState text="没有匹配对象" />
              )}
            </div>
            <div className="plaza-actions">
              <button className="primary-button" onClick={saveDisplay} disabled={savingDisplay || selectedDisplayObjectId === ""}>
                {savingDisplay ? <LoaderCircle size={16} className="spin-icon" /> : <Save size={16} />}
                保存展示
              </button>
              <button className="text-button compact-action" onClick={clearDisplay} disabled={savingDisplay || !status.my_display}>
                清除
              </button>
            </div>
          </section>

          <div className="library-toolbar plaza-toolbar mobile-open">
            <div className="search-box">
              <Search size={16} />
              <input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="搜索广场对象" aria-label="搜索广场对象" />
              <button className="search-clear-button" onClick={() => setQuery("")} disabled={!query} title="清空搜索" aria-label="清空搜索">
                <Trash2 size={15} />
              </button>
            </div>
            <label className="sort-control">
              <span>类型</span>
              <select value={filter} onChange={(event) => setFilter(event.target.value as ObjectType | "all")}>
                {typeFilterTabs.map((item) => (
                  <option key={item.value} value={item.value}>
                    {item.label}
                  </option>
                ))}
              </select>
            </label>
            <label className="sort-control">
              <span>排序</span>
              <select value={sortMode} onChange={(event) => setSortMode(event.target.value as PlazaSortMode)}>
                <option value="hot">热度</option>
                <option value="recent">最新</option>
              </select>
            </label>
          </div>

          {loadingList ? (
            <LoadingState label="读取广场展示" />
          ) : items.length ? (
            <div className="plaza-grid">
              {items.map((display) => (
                <PlazaObjectCard
                  key={display.id}
                  display={display}
                  currentUserId={user.id}
                  isAdmin={user.is_admin}
                  removing={removingDisplayId === display.id}
                  onPick={pickPlazaDisplay}
                  onRemove={removePlazaDisplay}
                  onToast={onToast}
                />
              ))}
            </div>
          ) : (
            <EmptyState text="暂无匹配展示" />
          )}

          <div className="pagination-row">
            <button onClick={() => void loadDisplays(Math.max(0, offset - limit))} disabled={loadingList || offset <= 0}>
              上一页
            </button>
            <span>{page + 1} / {pageCount}</span>
            <button onClick={() => void loadDisplays(offset + limit)} disabled={loadingList || offset + limit >= total}>
              下一页
            </button>
          </div>
        </>
      )}
    </section>
  );
}


function PlazaObjectCard({
  display,
  currentUserId,
  isAdmin,
  removing,
  onPick,
  onRemove,
  onToast
}: {
  display: PlazaDisplay;
  currentUserId: number;
  isAdmin: boolean;
  removing: boolean;
  onPick: (display: PlazaDisplay) => void;
  onRemove: (display: PlazaDisplay) => void;
  onToast: (message: string) => void;
}) {
  const isOwnDisplay = display.user_id === currentUserId;
  const nickname = isOwnDisplay ? `${display.nickname}（我）` : display.nickname;

  function handlePick() {
    if (isOwnDisplay) {
      onToast("自己的展示对象不能作为广场材料");
      return;
    }
    onPick(display);
  }

  return (
    <article className="plaza-display-card">
      <ObjectCard
        object={display.object}
        onPick={handlePick}
        onDetail={handlePick}
        onDragStart={(event) => event.preventDefault()}
        onToggleFavorite={() => undefined}
        favorite={false}
        highlighted={false}
        viewMode="standard"
        selectionMode={false}
        selected={isOwnDisplay}
        onToggleSelection={handlePick}
        longPressEnabled={false}
        onLongPressDetail={() => undefined}
        favoriteEnabled={false}
        draggable={false}
        className="plaza-object-card"
        metaText={`${typeLabels[display.object.type]} · ${nickname} · 热度 ${display.hotness}`}
      />
      {isAdmin && (
        <button className="danger-button subtle plaza-remove-button" onClick={() => onRemove(display)} disabled={removing}>
          {removing ? "撤下中" : "撤下"}
        </button>
      )}
    </article>
  );
}
