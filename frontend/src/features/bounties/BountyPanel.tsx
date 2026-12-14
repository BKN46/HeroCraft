import { Ban, Gem, LoaderCircle, PlusCircle, RefreshCcw, Search, Send, Target } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { api, type ApiRequestOptions } from "../../api";
import { isObjectUsable } from "../../gameRules";
import {
  EmptyState,
  LoadingState,
  SEARCH_DEBOUNCE_MS,
  errorText,
  formatUtc8DateTime,
  objectTitle,
  type CraftSlotItem,
  typeLabels,
  useDebouncedValue
} from "../../shared/common";
import type { Bounty, BountyMineResponse, BountyStatus, GameObject, User } from "../../types";
import { ObjectCard } from "../objects/ObjectLibrary";

const DEFAULT_REWARD_DIAMONDS = 100;

export function parseTargetNames(value: string): string[] {
  const seen = new Set<string>();
  return value
    .split(/[\n,，]/)
    .map((item) => item.trim())
    .filter(Boolean)
    .filter((item) => {
      if (seen.has(item)) return false;
      seen.add(item);
      return true;
    })
    .slice(0, 5);
}

export function matchingObjects(objects: GameObject[], bounty: Bounty): GameObject[] {
  const targetNames = new Set(bounty.target_names);
  return objects.filter((object) => isObjectUsable(object) && targetNames.has(object.name));
}

function bountyStatusLabel(status: string): string {
  if (status === "active") return "进行中";
  if (status === "claimed") return "已完成";
  if (status === "cancelled") return "已撤销";
  return status;
}

export function BountyPanel({
  objects,
  user,
  onSetCraftSlot,
  onUserPatched,
  onUserRefresh,
  onToast
}: {
  objects: GameObject[];
  user: User;
  onSetCraftSlot: (slot: CraftSlotItem) => void;
  onUserPatched: (patch: Partial<User>) => void;
  onUserRefresh: () => Promise<void>;
  onToast: (message: string) => void;
}) {
  const [status, setStatus] = useState<BountyStatus | null>(null);
  const [activeBounties, setActiveBounties] = useState<Bounty[]>([]);
  const [mine, setMine] = useState<BountyMineResponse | null>(null);
  const [query, setQuery] = useState("");
  const [targetInput, setTargetInput] = useState("");
  const [rewardDiamonds, setRewardDiamonds] = useState(DEFAULT_REWARD_DIAMONDS);
  const [selectedSubmitObjects, setSelectedSubmitObjects] = useState<Record<number, number | "">>({});
  const [loading, setLoading] = useState(false);
  const [action, setAction] = useState<string | null>(null);
  const [error, setError] = useState("");
  const debouncedQuery = useDebouncedValue(query, SEARCH_DEBOUNCE_MS);
  const targetNames = useMemo(() => parseTargetNames(targetInput), [targetInput]);
  const createDisabled =
    !!action ||
    !status ||
    status.remaining_today <= 0 ||
    targetNames.length <= 0 ||
    targetNames.some((item) => item.length > 120) ||
    rewardDiamonds < 100 ||
    rewardDiamonds > 1_000_000 ||
    user.diamonds < rewardDiamonds;

  async function loadBounties(options?: ApiRequestOptions) {
    setLoading(true);
    setError("");
    try {
      const params = new URLSearchParams();
      params.set("limit", "30");
      params.set("offset", "0");
      if (debouncedQuery.trim()) params.set("query", debouncedQuery.trim());
      const [nextStatus, active, nextMine] = await Promise.all([
        api.bountyStatus(options),
        api.bounties(`?${params.toString()}`, options),
        api.myBounties("?limit=10&offset=0", options)
      ]);
      if (options?.signal?.aborted) return;
      setStatus(nextStatus);
      setActiveBounties(active.items);
      setMine(nextMine);
    } catch (err) {
      setError(errorText(err));
    } finally {
      if (!options?.signal?.aborted) setLoading(false);
    }
  }

  useEffect(() => {
    const controller = new AbortController();
    void loadBounties({ signal: controller.signal, suppressRecoverableError: true });
    return () => controller.abort();
  }, [debouncedQuery, user.id]);

  async function createBounty() {
    if (createDisabled) return;
    setAction("create");
    setError("");
    try {
      await api.createBounty(targetNames, rewardDiamonds);
      setTargetInput("");
      setRewardDiamonds(DEFAULT_REWARD_DIAMONDS);
      onToast("悬赏已发布");
      await onUserRefresh();
      await loadBounties({ suppressRecoverableError: true });
    } catch (err) {
      setError(errorText(err));
    } finally {
      setAction(null);
    }
  }

  async function submitBounty(bounty: Bounty) {
    const objectId = selectedSubmitObjects[bounty.id];
    if (!objectId) {
      onToast("请选择提交对象");
      return;
    }
    setAction(`submit:${bounty.id}`);
    setError("");
    try {
      const response = await api.submitBounty(bounty.id, Number(objectId));
      onUserPatched({ diamonds: response.diamonds });
      onToast(`悬赏完成，获得 ${response.payout_diamonds} 钻石`);
      await loadBounties({ suppressRecoverableError: true });
    } catch (err) {
      setError(errorText(err));
    } finally {
      setAction(null);
    }
  }

  async function cancelBounty(bounty: Bounty) {
    if (bounty.publisher_user_id !== user.id || bounty.status !== "active") return;
    if (!window.confirm(`确认撤销“${bounty.target_names.join(" / ")}”悬赏？${bounty.reward_diamonds} 钻石将退回。`)) return;
    setAction(`cancel:${bounty.id}`);
    setError("");
    try {
      const response = await api.cancelBounty(bounty.id);
      onUserPatched({ diamonds: response.diamonds });
      onToast(`悬赏已撤销，退回 ${bounty.reward_diamonds} 钻石`);
      await loadBounties({ suppressRecoverableError: true });
    } catch (err) {
      setError(errorText(err));
    } finally {
      setAction(null);
    }
  }

  function pickTempMaterial(material: BountyStatus["temp_materials"][number]) {
    if (material.object.is_banned) {
      onToast("对象已封禁，无法作为临时材料");
      return;
    }
    onSetCraftSlot({
      object: material.object,
      source: { kind: "bounty_temp", tempMaterialId: material.id, remainingUses: material.remaining_uses }
    });
  }

  return (
    <section className="panel-column bounty-panel">
      <div className="section-heading">
        <h2>悬赏</h2>
        <button className="icon-text-button" onClick={() => void loadBounties()} disabled={loading}>
          {loading ? <LoaderCircle size={16} className="spin-icon" /> : <RefreshCcw size={16} />}
          刷新
        </button>
      </div>

      {error && <p className="form-error">{error}</p>}
      {loading && !status && <LoadingState label="读取悬赏" />}

      {status && (
        <section className="account-panel bounty-create-panel">
          <div className="wallet-heading">
            <h3>发布悬赏</h3>
            <span>{status.remaining_today}/{status.publish_limit}</span>
          </div>
          <textarea
            value={targetInput}
            onChange={(event) => setTargetInput(event.target.value)}
            placeholder="目标名称，换行或逗号分隔"
            aria-label="悬赏目标名称"
            maxLength={650}
            rows={3}
            disabled={!!action || status.remaining_today <= 0}
          />
          <div className="bounty-target-preview">
            {targetNames.length ? targetNames.map((target) => <span key={target}>{target}</span>) : <span>未选择目标</span>}
          </div>
          <div className="bounty-create-row">
            <label className="sort-control">
              <span>钻石</span>
              <input
                type="number"
                min={100}
                max={1_000_000}
                value={rewardDiamonds}
                onChange={(event) => setRewardDiamonds(Number(event.target.value))}
                disabled={!!action || status.remaining_today <= 0}
              />
            </label>
            <div className="bounty-payout-preview">
              <Gem size={16} />
              <span>提交者 {Math.floor(rewardDiamonds * 0.8)}</span>
            </div>
            <button className="primary-button" onClick={createBounty} disabled={createDisabled}>
              {action === "create" ? <LoaderCircle size={16} className="spin-icon" /> : <PlusCircle size={16} />}
              发布
            </button>
          </div>
          {status.remaining_today <= 0 && <p className="muted">今日发布次数已用完。</p>}
          {user.diamonds < rewardDiamonds && <p className="form-error">钻石不足。</p>}
        </section>
      )}

      {status?.temp_materials.length ? (
        <section className="account-panel">
          <div className="wallet-heading">
            <h3>临时材料</h3>
            <span>{status.temp_materials.length}</span>
          </div>
          <div className="plaza-grid bounty-temp-grid">
            {status.temp_materials.map((material) => (
              <ObjectCard
                key={material.id}
                object={material.object}
                onPick={() => pickTempMaterial(material)}
                onDetail={() => pickTempMaterial(material)}
                onDragStart={(event) => event.preventDefault()}
                onToggleFavorite={() => undefined}
                favorite={false}
                highlighted={false}
                viewMode="compact"
                selectionMode={false}
                selected={false}
                onToggleSelection={() => pickTempMaterial(material)}
                longPressEnabled={false}
                onLongPressDetail={() => undefined}
                favoriteEnabled={false}
                draggable={false}
                className="plaza-picker-card"
                metaText={`剩余 ${material.remaining_uses}/${material.total_uses}`}
              />
            ))}
          </div>
        </section>
      ) : null}

      <div className="library-toolbar plaza-toolbar mobile-open">
        <div className="search-box">
          <Search size={16} />
          <input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="搜索目标名称" aria-label="搜索悬赏目标" />
        </div>
      </div>

      <section className="bounty-list">
        <div className="wallet-heading">
          <h3>悬赏列表</h3>
          <span>{activeBounties.length}</span>
        </div>
        {loading && status ? <LoadingState label="刷新悬赏" /> : null}
        {!loading && !activeBounties.length ? <EmptyState text="暂无悬赏" /> : null}
        {activeBounties.map((bounty) => {
          const options = matchingObjects(objects, bounty);
          const selected = selectedSubmitObjects[bounty.id] ?? "";
          const isOwn = bounty.publisher_user_id === user.id;
          return (
            <article className="account-panel bounty-card" key={bounty.id}>
              <div className="bounty-card-header">
                <div>
                  <strong>{bounty.target_names.join(" / ")}</strong>
                  <small>{bounty.publisher_nickname} · {formatUtc8DateTime(bounty.created_at)}</small>
                </div>
                <span className="bounty-reward"><Gem size={15} /> {bounty.reward_diamonds}</span>
              </div>
              <div className="bounty-meta-row">
                <span><Target size={15} /> 可得 {bounty.payout_diamonds}</span>
                <span>{bountyStatusLabel(bounty.status)}</span>
              </div>
              <div className="bounty-submit-row">
                {isOwn ? (
                  <button
                    className="danger-button subtle"
                    onClick={() => void cancelBounty(bounty)}
                    disabled={!!action}
                    title="撤销悬赏并退回奖励钻石"
                  >
                    {action === `cancel:${bounty.id}` ? <LoaderCircle size={16} className="spin-icon" /> : <Ban size={16} />}
                    撤销
                  </button>
                ) : (
                  <>
                    <select
                      value={selected}
                      onChange={(event) => setSelectedSubmitObjects((current) => ({ ...current, [bounty.id]: Number(event.target.value) || "" }))}
                      disabled={!options.length || !!action}
                      aria-label="选择提交对象"
                    >
                      <option value="">{options.length ? "选择对象" : "无匹配对象"}</option>
                      {options.map((object) => (
                        <option key={object.id} value={object.id}>
                          {object.emoji} {object.name} · {typeLabels[object.type]}
                        </option>
                      ))}
                    </select>
                    <button className="primary-button" onClick={() => void submitBounty(bounty)} disabled={!selected || !!action}>
                      {action === `submit:${bounty.id}` ? <LoaderCircle size={16} className="spin-icon" /> : <Send size={16} />}
                      提交
                    </button>
                  </>
                )}
              </div>
            </article>
          );
        })}
      </section>

      {mine && (
        <section className="account-panel bounty-mine-panel">
          <div className="wallet-heading">
            <h3>我的记录</h3>
            <span>{mine.published.total + mine.completed.total}</span>
          </div>
          <div className="bounty-history-grid">
            {[...mine.published.items, ...mine.completed.items].slice(0, 12).map((bounty) => (
              <article className="bounty-history-item" key={`${bounty.publisher_user_id === user.id ? "pub" : "done"}:${bounty.id}`}>
                <strong>{bounty.target_names.join(" / ")}</strong>
                <span>{bountyStatusLabel(bounty.status)} · {bounty.publisher_user_id === user.id ? "我发布" : `获 ${bounty.payout_diamonds}`}</span>
                {bounty.claimed_object && <small>{objectTitle(bounty.claimed_object)}</small>}
              </article>
            ))}
          </div>
        </section>
      )}
    </section>
  );
}
