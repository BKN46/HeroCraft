import { FlaskConical, LoaderCircle, RefreshCcw, RotateCcw, Search, Send, Trophy, Undo2, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { api, isAbortError } from "../../api";
import { craftOperationLabel, craftOperationSymbol, errorText } from "../../shared/common";
import type {
  CraftOperation,
  GameObject,
  SpeedrunBootstrapResponse,
  SpeedrunLeaderboardResponse,
  SpeedrunRecord,
  SpeedrunStep,
  User
} from "../../types";
import { ObjectCard } from "../objects/ObjectLibrary";

const SPEEDRUN_SESSION_STORAGE_KEY = "herocraft_speedrun_session_v1";

type StoredSpeedrunSession = {
  inventory_object_ids: number[];
  steps: SpeedrunStep[];
  previous_step_token: string | null;
  updated_at: string;
};

export type SpeedrunUndoState = {
  inventory_object_ids: number[];
  steps: SpeedrunStep[];
  previous_step_token: string | null;
  removed_step_index: number;
};

function uniqueIds(values: number[]): number[] {
  const seen = new Set<number>();
  const result: number[] = [];
  for (const value of values) {
    if (!Number.isInteger(value) || value <= 0 || seen.has(value)) continue;
    seen.add(value);
    result.push(value);
  }
  return result;
}

function readStoredSession(): StoredSpeedrunSession | null {
  if (typeof window === "undefined") return null;
  try {
    const value = JSON.parse(window.localStorage.getItem(SPEEDRUN_SESSION_STORAGE_KEY) ?? "null");
    if (!value || typeof value !== "object") return null;
    const inventory = Array.isArray(value.inventory_object_ids) ? uniqueIds(value.inventory_object_ids) : [];
    const steps = Array.isArray(value.steps) ? value.steps : [];
    const token = typeof value.previous_step_token === "string" ? value.previous_step_token : null;
    if (inventory.length < 4 || steps.length > 200) return null;
    return {
      inventory_object_ids: inventory,
      steps,
      previous_step_token: token,
      updated_at: typeof value.updated_at === "string" ? value.updated_at : new Date().toISOString()
    };
  } catch {
    return null;
  }
}

function writeStoredSession(session: StoredSpeedrunSession): void {
  if (typeof window === "undefined") return;
  window.localStorage.setItem(SPEEDRUN_SESSION_STORAGE_KEY, JSON.stringify(session));
}

function removeStoredSession(): void {
  if (typeof window === "undefined") return;
  window.localStorage.removeItem(SPEEDRUN_SESSION_STORAGE_KEY);
}

function objectLabel(object: GameObject): string {
  return `${object.emoji} ${object.name}`;
}

export function previousSpeedrunState(steps: SpeedrunStep[], initialObjectIds: number[]): SpeedrunUndoState | null {
  const removed = steps.length ? steps[steps.length - 1] : undefined;
  if (!removed) return null;
  const nextSteps = steps.slice(0, -1);
  const previous = nextSteps.length ? nextSteps[nextSteps.length - 1] : undefined;
  return {
    inventory_object_ids: previous ? uniqueIds(previous.inventory_object_ids) : uniqueIds(initialObjectIds),
    steps: nextSteps,
    previous_step_token: previous?.step_token ?? null,
    removed_step_index: removed.step_index
  };
}

export function SpeedrunPanel({
  user,
  objects,
  onObjectsChanged,
  onUserChanged,
  onToast
}: {
  user: User;
  objects: GameObject[];
  onObjectsChanged: (objects: GameObject[]) => Promise<void>;
  onUserChanged: () => Promise<void>;
  onToast: (message: string) => void;
}) {
  const [bootstrap, setBootstrap] = useState<SpeedrunBootstrapResponse | null>(null);
  const [inventoryIds, setInventoryIds] = useState<number[]>([]);
  const [steps, setSteps] = useState<SpeedrunStep[]>([]);
  const [previousStepToken, setPreviousStepToken] = useState<string | null>(null);
  const [slots, setSlots] = useState<[GameObject | null, GameObject | null]>([null, null]);
  const [operation, setOperation] = useState<CraftOperation>("add");
  const [query, setQuery] = useState("");
  const [resultText, setResultText] = useState("");
  const [resultKind, setResultKind] = useState<"success" | "failed" | "known" | "">("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [leaderboardLoading, setLeaderboardLoading] = useState(false);
  const [leaderboard, setLeaderboard] = useState<SpeedrunLeaderboardResponse | null>(null);
  const [selectedSubmitId, setSelectedSubmitId] = useState<number | "">("");
  const [recordDetail, setRecordDetail] = useState<SpeedrunRecord | null>(null);
  const [recordLoadingId, setRecordLoadingId] = useState<number | null>(null);
  const [mobileView, setMobileView] = useState<"craft" | "leaderboard">("craft");

  const initialIds = useMemo(() => new Set((bootstrap?.initial_objects ?? []).map((object) => object.id)), [bootstrap]);
  const maxSteps = bootstrap?.max_steps ?? 200;
  const availableStamina = user.stamina + user.permanent_stamina;
  const selectedBannedObject = slots.find((object): object is GameObject => Boolean(object?.is_banned));

  const knownObjects = useMemo(() => {
    const map = new Map<number, GameObject>();
    for (const object of objects) map.set(object.id, object);
    for (const object of bootstrap?.initial_objects ?? []) map.set(object.id, object);
    if (bootstrap?.main_challenge.object) map.set(bootstrap.main_challenge.object.id, bootstrap.main_challenge.object);
    if (leaderboard?.object) map.set(leaderboard.object.id, leaderboard.object);
    for (const step of steps) {
      map.set(step.ingredient_a.id, step.ingredient_a);
      map.set(step.ingredient_b.id, step.ingredient_b);
      if (step.result) map.set(step.result.id, step.result);
    }
    return map;
  }, [bootstrap, leaderboard, objects, steps]);

  const inventoryObjects = useMemo(
    () => inventoryIds.map((id) => knownObjects.get(id)).filter((object): object is GameObject => Boolean(object)),
    [inventoryIds, knownObjects]
  );
  const filteredInventory = useMemo(() => {
    const term = query.trim().toLowerCase();
    if (!term) return inventoryObjects;
    return inventoryObjects.filter((object) => `${object.name} ${object.description ?? ""}`.toLowerCase().includes(term));
  }, [inventoryObjects, query]);
  const submitCandidates = useMemo(() => {
    const map = new Map<number, GameObject>();
    for (const step of steps) {
      if (step.success && step.result && !initialIds.has(step.result.id)) map.set(step.result.id, step.result);
    }
    return [...map.values()];
  }, [initialIds, steps]);
  const craftDisabled =
    busy ||
    !slots[0] ||
    !slots[1] ||
    steps.length >= maxSteps ||
    availableStamina <= 0 ||
    Boolean(selectedBannedObject);

  async function loadBootstrap() {
    setLoading(true);
    try {
      const response = await api.speedrunBootstrap();
      setBootstrap(response);
      setLeaderboard(response.leaderboard ?? null);
      const stored = readStoredSession();
      if (stored) {
        setInventoryIds(stored.inventory_object_ids);
        setSteps(stored.steps);
        setPreviousStepToken(stored.previous_step_token);
      } else {
        setInventoryIds(response.initial_objects.map((object) => object.id));
        setSteps([]);
        setPreviousStepToken(null);
      }
    } catch (err) {
      if (!isAbortError(err)) onToast(errorText(err));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void loadBootstrap();
  }, []);

  useEffect(() => {
    if (!bootstrap || !inventoryIds.length) return;
    writeStoredSession({
      inventory_object_ids: inventoryIds,
      steps,
      previous_step_token: previousStepToken,
      updated_at: new Date().toISOString()
    });
  }, [bootstrap, inventoryIds, previousStepToken, steps]);

  function addToSlot(object: GameObject) {
    if (object.is_banned) {
      onToast(`${object.name} 已封禁，不能用于竞速`);
      return;
    }
    setSlots(([first, second]) => {
      if (!first) return [object, second];
      if (!second) return [first, object];
      return [second, object];
    });
  }

  function clearSlots() {
    setSlots([null, null]);
  }

  function resetRun() {
    if (!bootstrap) return;
    const confirmed =
      typeof window === "undefined" ||
      window.confirm("重置会清空当前竞速局的步骤、槽位和提交选择；已发现对象和已消耗体力不会回滚。确定继续？");
    if (!confirmed) return;
    setInventoryIds(bootstrap.initial_objects.map((object) => object.id));
    setSteps([]);
    setPreviousStepToken(null);
    setSlots([null, null]);
    setSelectedSubmitId("");
    setResultText("");
    setResultKind("");
    setRecordDetail(null);
    removeStoredSession();
    onToast("竞速局已重置");
  }

  function undoLastStep() {
    if (!bootstrap || !steps.length) return;
    const undoState = previousSpeedrunState(steps, bootstrap.initial_objects.map((object) => object.id));
    if (!undoState) return;
    const allowedIds = new Set(undoState.inventory_object_ids);
    const candidateIds = new Set(
      undoState.steps
        .filter((step) => step.success && step.result && !initialIds.has(step.result.id))
        .map((step) => step.result!.id)
    );
    setInventoryIds(undoState.inventory_object_ids);
    setSteps(undoState.steps);
    setPreviousStepToken(undoState.previous_step_token);
    setSlots(([first, second]) => [
      first && allowedIds.has(first.id) ? first : null,
      second && allowedIds.has(second.id) ? second : null
    ]);
    setSelectedSubmitId((current) => (current && candidateIds.has(Number(current)) ? current : ""));
    setRecordDetail(null);
    setResultText(`已撤销第 ${undoState.removed_step_index} 步`);
    setResultKind("known");
  }

  async function craft() {
    const [first, second] = slots;
    if (!first || !second) return;
    if (steps.length >= maxSteps) {
      setResultText("已达 200 步，只能提交或重置");
      setResultKind("failed");
      return;
    }
    if (availableStamina <= 0) {
      setResultText("体力不足");
      setResultKind("failed");
      return;
    }
    if (selectedBannedObject) {
      setResultText(`${selectedBannedObject.name} 已封禁`);
      setResultKind("failed");
      return;
    }
    setBusy(true);
    setResultText("");
    setResultKind("");
    try {
      const response = await api.speedrunCraft({
        step_index: steps.length + 1,
        inventory_object_ids: inventoryIds,
        previous_step_token: previousStepToken,
        ingredient_ids: [first.id, second.id],
        operation
      });
      setSteps((current) => [...current, response.step]);
      setInventoryIds(response.inventory_object_ids);
      setPreviousStepToken(response.step_token);
      if (response.success && response.result) {
        const merged = [...objects.filter((item) => item.id !== response.result!.id), response.result];
        await onObjectsChanged(merged);
        setSelectedSubmitId(response.result.id);
        setResultText(`${response.result.emoji} ${response.result.name}`);
        setResultKind("success");
      } else {
        setResultText(response.failure_reason ?? "合成失败");
        setResultKind("failed");
      }
      await onUserChanged();
    } catch (err) {
      setResultText(errorText(err));
      setResultKind("failed");
    } finally {
      setBusy(false);
    }
  }

  async function submit() {
    if (!selectedSubmitId || !steps.length) return;
    setSubmitting(true);
    try {
      const response = await api.submitSpeedrun(Number(selectedSubmitId), steps.map((step) => step.step_token));
      setLeaderboard(response.leaderboard);
      setRecordDetail(response.record);
      onToast(response.improved ? `竞速入榜：${response.record.step_count} 步` : "已记录挑战次数，个人最佳未变化");
    } catch (err) {
      onToast(errorText(err));
    } finally {
      setSubmitting(false);
    }
  }

  async function loadMainChallengeLeaderboard() {
    setLeaderboardLoading(true);
    setRecordDetail(null);
    try {
      setLeaderboard(await api.speedrunLeaderboard());
    } catch (err) {
      onToast(errorText(err));
    } finally {
      setLeaderboardLoading(false);
    }
  }

  async function loadRecord(recordId: number) {
    setRecordLoadingId(recordId);
    try {
      setRecordDetail(await api.speedrunRecord(recordId));
    } catch (err) {
      onToast(errorText(err));
    } finally {
      setRecordLoadingId(null);
    }
  }

  const actionLabel = craftOperationLabel(operation);
  const showingMainLeaderboard = Boolean(
    leaderboard && bootstrap?.main_challenge.object_id && leaderboard.object.id === bootstrap.main_challenge.object_id
  );

  return (
    <section className={`tool-layout speedrun-layout speedrun-mobile-${mobileView}`}>
      <div className="segmented speedrun-mobile-tabs" role="tablist" aria-label="竞速移动端视图">
        <button
          type="button"
          className={mobileView === "craft" ? "active" : ""}
          onClick={() => setMobileView("craft")}
          role="tab"
          aria-selected={mobileView === "craft"}
        >
          合成
        </button>
        <button
          type="button"
          className={mobileView === "leaderboard" ? "active" : ""}
          onClick={() => setMobileView("leaderboard")}
          role="tab"
          aria-selected={mobileView === "leaderboard"}
        >
          榜单
        </button>
      </div>
      <div className="craft-zone speedrun-zone">
        <div className="craft-sticky-panel">
          <div className="section-heading">
            <h2>竞速</h2>
            <button className="icon-text-button" onClick={() => void loadBootstrap()} disabled={loading || busy || submitting}>
              <RefreshCcw size={16} className={loading ? "spin-icon" : ""} />
              {loading ? "刷新中" : "刷新"}
            </button>
          </div>

          <article className="speedrun-challenge-strip">
            <div>
              <small>主挑战</small>
              <strong>
                {bootstrap?.main_challenge.object
                  ? objectLabel(bootstrap.main_challenge.object)
                  : bootstrap?.main_challenge.detail ?? "读取中"}
              </strong>
            </div>
            <div className="speedrun-counter">
              <strong>{steps.length}</strong>
              <span>/ {maxSteps} 步</span>
            </div>
            <div>
              <small>体力</small>
              <strong>{availableStamina}</strong>
            </div>
          </article>

          <div className="slots-row speedrun-slots-row">
            <button className={slots[0] ? "craft-slot filled" : "craft-slot"} onClick={() => setSlots(([, second]) => [null, second])}>
              <span>{slots[0]?.emoji ?? "＋"}</span>
              <strong>{slots[0]?.name ?? "选择材料"}</strong>
            </button>
            <button
              className="craft-operator-button"
              onClick={() => setOperation((current) => (current === "add" ? "subtract" : "add"))}
              title="切换加法/减法合成"
              aria-label={`当前为${craftOperationLabel(operation)}，点击切换`}
            >
              {craftOperationSymbol(operation)}
            </button>
            <button className={slots[1] ? "craft-slot filled" : "craft-slot"} onClick={() => setSlots(([first]) => [first, null])}>
              <span>{slots[1]?.emoji ?? "＋"}</span>
              <strong>{slots[1]?.name ?? "选择材料"}</strong>
            </button>
            <button className={busy ? "combine-button busy" : "combine-button"} onClick={() => void craft()} disabled={craftDisabled}>
              {busy ? <LoaderCircle size={20} className="spin-icon" /> : <FlaskConical size={20} />}
              {busy
                ? `${actionLabel}中`
                : steps.length >= maxSteps
                  ? "已达上限"
                  : availableStamina <= 0
                    ? "体力不足"
                    : actionLabel}
            </button>
            <button className="icon-button" onClick={clearSlots} disabled={busy || (!slots[0] && !slots[1])} title="清空槽位" aria-label="清空槽位">
              <X size={18} />
            </button>
            <button className="icon-button" onClick={undoLastStep} disabled={busy || submitting || !steps.length} title="撤销上一步" aria-label="撤销上一步">
              <Undo2 size={18} />
            </button>
            <button className="icon-button" onClick={resetRun} disabled={busy || submitting || !bootstrap} title="重置竞速" aria-label="重置竞速">
              <RotateCcw size={18} />
            </button>
          </div>

          {resultText && <div className={`result-strip ${resultKind}`}>{resultText}</div>}

          <div className="speedrun-submit-row">
            <select value={selectedSubmitId} onChange={(event) => setSelectedSubmitId(event.target.value ? Number(event.target.value) : "")} aria-label="选择竞速提交对象">
              <option value="">选择本局产物提交</option>
              {submitCandidates.map((object) => (
                <option key={object.id} value={object.id}>
                  {object.emoji} {object.name}
                </option>
              ))}
            </select>
            <button className="primary-button" onClick={() => void submit()} disabled={submitting || !selectedSubmitId || !steps.length}>
              <Send size={18} />
              {submitting ? "提交中" : "提交竞速"}
            </button>
          </div>
        </div>

        <div className="speedrun-inventory-toolbar">
          <div className="search-box">
            <Search size={16} />
            <input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="搜索当前竞速对象" aria-label="搜索当前竞速对象" />
          </div>
          <span className="muted">当前局 {inventoryObjects.length} 个对象</span>
        </div>

        <div className="object-grid compact speedrun-object-grid">
          {filteredInventory.map((object) => (
            <ObjectCard
              key={object.id}
              object={object}
              onPick={addToSlot}
              onDetail={() => undefined}
              onDragStart={(event) => event.preventDefault()}
              onToggleFavorite={() => undefined}
              favorite={false}
              highlighted={false}
              viewMode="compact"
              selectionMode={false}
              selected={false}
              onToggleSelection={() => undefined}
              longPressEnabled={false}
              onLongPressDetail={() => undefined}
              favoriteEnabled={false}
              draggable={false}
              className="speedrun-object-card"
            />
          ))}
        </div>

        <section className="speedrun-history">
          <div className="section-heading">
            <h3>合成顺序</h3>
            <span className="muted">{steps.length ? `${steps.length} 步` : "尚未开始"}</span>
          </div>
          {!steps.length && <p className="muted">从基础四元素开始，所有有效竞速尝试都会记录在这里。</p>}
          {steps.map((step) => (
            <article key={step.step_index} className={step.success ? "speedrun-step-row" : "speedrun-step-row failed"}>
              <strong>#{step.step_index}</strong>
              <span>{objectLabel(step.ingredient_a)} {craftOperationSymbol(step.operation)} {objectLabel(step.ingredient_b)}</span>
              <em>{step.success && step.result ? `= ${objectLabel(step.result)}` : step.failure_reason ?? "失败"}</em>
            </article>
          ))}
        </section>
      </div>

      <aside className="detail-pane open feature-pane speedrun-board-pane" aria-label="竞速榜">
        <div className="detail-scroll side-panel-scroll">
          <div className="section-heading">
            <h3><Trophy size={18} /> 竞速榜</h3>
            <button className="icon-text-button" onClick={() => void loadMainChallengeLeaderboard()} disabled={leaderboardLoading}>
              <RefreshCcw size={16} className={leaderboardLoading ? "spin-icon" : ""} />
              {leaderboardLoading ? "刷新中" : showingMainLeaderboard ? "刷新" : "主挑战榜"}
            </button>
          </div>
          {leaderboard ? (
            <>
              <article className="speedrun-board-target">
                <span>{leaderboard.object.emoji}</span>
                <div>
                  <strong>{leaderboard.object.name}</strong>
                  <small>{leaderboard.total_challenge_count} 次有效提交 · {leaderboard.challenger_count} 人</small>
                </div>
              </article>
              {!leaderboard.entries.length && <p className="muted">还没有玩家完成这个竞速。</p>}
              <div className="speedrun-rank-list">
                {leaderboard.entries.map((entry) => (
                  <article key={entry.record_id} className="speedrun-rank-row">
                    <strong>#{entry.rank}</strong>
                    <div>
                      <b>{entry.nickname}</b>
                      <small>{entry.step_count} 步 · {entry.challenge_count} 次提交</small>
                    </div>
                    <button className="text-button" onClick={() => void loadRecord(entry.record_id)} disabled={recordLoadingId === entry.record_id}>
                      {recordLoadingId === entry.record_id ? "读取中" : "展开"}
                    </button>
                  </article>
                ))}
              </div>
              {leaderboard.current_player && (
                <p className="speedrun-current-player">
                  我的最佳：第 {leaderboard.current_player.rank} 名 · {leaderboard.current_player.step_count} 步 · {leaderboard.current_player.challenge_count} 次提交
                </p>
              )}
            </>
          ) : (
            <p className="muted">暂无可展示榜单。</p>
          )}

          {recordDetail && (
            <section className="speedrun-record-detail">
              <div className="section-heading">
                <h3>{recordDetail.nickname} 的路线</h3>
                <span className="muted">{recordDetail.step_count} 步</span>
              </div>
              {recordDetail.steps.map((step) => (
                <article key={step.step_index} className={step.success ? "speedrun-step-row compact" : "speedrun-step-row compact failed"}>
                  <strong>#{step.step_index}</strong>
                  <span>{step.ingredient_a.emoji} {step.ingredient_a.name} {craftOperationSymbol(step.operation)} {step.ingredient_b.emoji} {step.ingredient_b.name}</span>
                  <em>{step.success && step.result ? `${step.result.emoji} ${step.result.name}` : step.failure_reason ?? "失败"}</em>
                </article>
              ))}
            </section>
          )}
        </div>
      </aside>
    </section>
  );
}
