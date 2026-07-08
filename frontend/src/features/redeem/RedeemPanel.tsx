import { Boxes, FlaskConical, Gamepad2, Gem, Gift, RefreshCcw } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../../api";
import { EmptyState, LoadingState, errorText } from "../../shared/common";
import type { AdminCodeBatch, PlazaStatus, User, WalletExchangeTarget } from "../../types";

const OBJECT_STORAGE_PURCHASE_UNIT = 100;
const OBJECT_STORAGE_PURCHASE_COST = 100;
const OBJECT_STORAGE_MAX_LIMIT = 5000;

export function RedeemPanel({
  isAdmin,
  onToast,
  onUserChanged,
  onWalletChanged,
  currentUser
}: {
  isAdmin: boolean;
  onToast: (message: string) => void;
  onUserChanged: () => Promise<void>;
  onWalletChanged: (
    patch: Pick<
      User,
      | "diamonds"
      | "stamina"
      | "stamina_max"
      | "stamina_reserve"
      | "stamina_reserve_max"
      | "battle_chances"
      | "object_storage_count"
      | "object_storage_limit"
    > & {
      stamina_next_recovery_at?: string | null;
      stamina_reserve_next_recovery_at?: string | null;
    }
  ) => void;
  currentUser: User;
}) {
  const [code, setCode] = useState("");
  const [batch, setBatch] = useState("launch");
  const [count, setCount] = useState(10);
  const [reward, setReward] = useState(3000);
  const [staminaAmount, setStaminaAmount] = useState(1);
  const [chanceAmount, setChanceAmount] = useState(1);
  const [storageAmount, setStorageAmount] = useState(1);
  const [note, setNote] = useState("");
  const [created, setCreated] = useState<string[]>([]);
  const [batches, setBatches] = useState<AdminCodeBatch[]>([]);
  const [redeeming, setRedeeming] = useState(false);
  const [creating, setCreating] = useState(false);
  const [exchanging, setExchanging] = useState("");
  const [adminLoading, setAdminLoading] = useState(false);
  const [plazaStatus, setPlazaStatus] = useState<PlazaStatus | null>(null);
  const [plazaLoading, setPlazaLoading] = useState(false);

  async function redeem() {
    setRedeeming(true);
    try {
      const result = await api.redeem(code);
      await onUserChanged();
      onToast(`获得 ${result.reward_diamonds} 钻石`);
    } catch (err) {
      onToast(errorText(err));
    } finally {
      setRedeeming(false);
    }
  }

  async function createCodes() {
    setCreating(true);
    try {
      const result = await api.createCodes(batch, count, reward, note || undefined);
      setCreated(result.codes);
      await loadAdminBatches();
      onToast("兑换码已生成");
    } catch (err) {
      onToast(errorText(err));
    } finally {
      setCreating(false);
    }
  }

  async function exchange(target: WalletExchangeTarget, amount: number) {
    setExchanging(target);
    try {
      const result = await api.exchangeWallet(target, amount);
      onWalletChanged({
        diamonds: result.diamonds,
        stamina: result.stamina,
        stamina_max: result.stamina_max,
        stamina_next_recovery_at: result.stamina_next_recovery_at,
        stamina_reserve: result.stamina_reserve,
        stamina_reserve_max: result.stamina_reserve_max,
        stamina_reserve_next_recovery_at: result.stamina_reserve_next_recovery_at,
        battle_chances: result.battle_chances,
        object_storage_count: result.object_storage_count,
        object_storage_limit: result.object_storage_limit
      });
      if (target === "plaza_craft") {
        setPlazaStatus((current) => ({
          unlocked: current?.unlocked ?? true,
          discovered_count: current?.discovered_count ?? 0,
          required_discoveries: current?.required_discoveries ?? 300,
          my_display: current?.my_display ?? null,
          daily_limit: result.plaza_craft_daily_limit,
          used_today: result.plaza_craft_used_today,
          remaining_today: result.plaza_craft_remaining_today,
          purchased_today: result.plaza_craft_purchased_today,
          next_purchase_cost: result.plaza_craft_next_cost
        }));
      }
      void onUserChanged().catch(() => undefined);
      const toast =
        target === "stamina"
          ? "体力兑换完成"
          : target === "battle_chance"
            ? "挑战次数兑换完成"
            : target === "object_storage"
              ? "对象库容量兑换完成"
              : "广场合成次数兑换完成";
      onToast(toast);
    } catch (err) {
      onToast(errorText(err));
    } finally {
      setExchanging("");
    }
  }

  async function loadAdminBatches() {
    if (!isAdmin) return;
    setAdminLoading(true);
    try {
      const batchRows = await api.adminCodeBatches();
      setBatches(batchRows);
    } catch (err) {
      onToast(errorText(err));
    } finally {
      setAdminLoading(false);
    }
  }

  async function loadPlazaStatus() {
    setPlazaLoading(true);
    try {
      const status = await api.plazaStatus({ suppressRecoverableError: true });
      setPlazaStatus(status);
    } catch {
      setPlazaStatus(null);
    } finally {
      setPlazaLoading(false);
    }
  }

  useEffect(() => {
    loadAdminBatches();
  }, [isAdmin]);

  useEffect(() => {
    void loadPlazaStatus();
  }, [currentUser.id]);

  const staminaCost = staminaAmount * 100;
  const chanceCost = chanceAmount * 1000;
  const storageAdded = storageAmount * OBJECT_STORAGE_PURCHASE_UNIT;
  const storageCost = storageAmount * OBJECT_STORAGE_PURCHASE_COST;
  const storageMaxAmount = Math.max(
    0,
    Math.floor((OBJECT_STORAGE_MAX_LIMIT - currentUser.object_storage_limit) / OBJECT_STORAGE_PURCHASE_UNIT)
  );
  const plazaCost = plazaStatus?.next_purchase_cost ?? 1000;
  const staminaWouldExceed = currentUser.stamina + staminaAmount > currentUser.stamina_max;
  const storageWouldExceed = currentUser.object_storage_limit + storageAdded > OBJECT_STORAGE_MAX_LIMIT;
  const staminaExchangeDisabled = !!exchanging || staminaAmount <= 0 || staminaWouldExceed || currentUser.diamonds < staminaCost;
  const chanceExchangeDisabled = !!exchanging || chanceAmount <= 0 || currentUser.diamonds < chanceCost;
  const storageExchangeDisabled =
    !!exchanging || storageAmount <= 0 || storageWouldExceed || currentUser.diamonds < storageCost;
  const plazaExchangeDisabled = !!exchanging || plazaLoading || !plazaStatus?.unlocked || currentUser.diamonds < plazaCost;
  const plazaProgressText = plazaStatus
    ? plazaStatus.unlocked
      ? `今日剩余 ${plazaStatus.remaining_today}/${plazaStatus.daily_limit} · 已购买 ${plazaStatus.purchased_today} 次`
      : `发现 ${plazaStatus.discovered_count}/${plazaStatus.required_discoveries} 个对象后解锁`
    : "广场状态暂不可用";

  return (
    <section className="panel-column">
      <div className="section-heading">
        <h2>兑换</h2>
      </div>
      <div className="redeem-row">
        <input value={code} onChange={(event) => setCode(event.target.value)} placeholder="兑换码" aria-label="兑换码" />
        <button className="primary-button" onClick={redeem} disabled={redeeming || !code.trim()}>
          <Gift size={18} />
          {redeeming ? "兑换中" : "兑换"}
        </button>
      </div>
      <a className="sponsor-card" href="https://pay.ldxp.cn/item/uj18jo" target="_blank" rel="noreferrer">
        <Gift size={18} />
        <span>赞助获取钻石</span>
      </a>
      <section className="wallet-panel">
        <div className="wallet-heading">
          <div>
            <h3>钻石钱包</h3>
            <p className="muted">兑换码会发放钻石；钻石可用于补充体力和挑战次数。</p>
          </div>
        </div>
        <div className="wallet-stats">
          <span><strong>{currentUser.diamonds}</strong> 钻石</span>
          <span><strong>{currentUser.wish_points}</strong> 许愿值</span>
          <span><strong>{currentUser.stamina}/{currentUser.stamina_max}</strong> 体力</span>
          <span><strong>{currentUser.stamina_reserve}/{currentUser.stamina_reserve_max}</strong> 休息储备</span>
          <span><strong>{currentUser.battle_chances}</strong> 挑战次数</span>
          <span><strong>{currentUser.object_storage_count}/{currentUser.object_storage_limit}</strong> 对象库</span>
          <span><strong>{plazaStatus ? plazaStatus.remaining_today : "--"}</strong> 广场合成</span>
        </div>
        <div className="wallet-exchange-grid">
          <article className="wallet-exchange-card">
            <div>
              <h4><FlaskConical size={17} /> 购买体力</h4>
              <p>每 100 钻石兑换 1 点普通体力，不能超过上限 {currentUser.stamina_max}，不会补充休息储备。</p>
            </div>
            <label>
              兑换数量
              <input type="number" min={1} max={currentUser.stamina_max} value={staminaAmount} onChange={(event) => setStaminaAmount(Number(event.target.value))} />
            </label>
            <div className="wallet-exchange-footer">
              <span>消耗 {staminaCost} 钻石</span>
              <button
                className="icon-text-button"
                onClick={() => exchange("stamina", staminaAmount)}
                disabled={staminaExchangeDisabled}
              >
                {exchanging === "stamina" ? "兑换中" : staminaWouldExceed ? "已达上限" : "兑换体力"}
              </button>
            </div>
          </article>
          <article className="wallet-exchange-card">
            <div>
              <h4><Gamepad2 size={17} /> 购买挑战次数</h4>
              <p>每 1000 钻石兑换 1 次挑战次数，用于发起战斗匹配。</p>
            </div>
            <label>
              兑换数量
              <input type="number" min={1} max={1000} value={chanceAmount} onChange={(event) => setChanceAmount(Number(event.target.value))} />
            </label>
            <div className="wallet-exchange-footer">
              <span>消耗 {chanceCost} 钻石</span>
              <button
                className="icon-text-button"
                onClick={() => exchange("battle_chance", chanceAmount)}
                disabled={chanceExchangeDisabled}
              >
                {exchanging === "battle_chance" ? "兑换中" : "兑换挑战次数"}
              </button>
            </div>
          </article>
          <article className="wallet-exchange-card">
            <div>
              <h4><Gem size={17} /> 购买广场合成</h4>
              <p>每日购买价格逐次翻倍：第 1 次 1000 钻石，第 2 次 2000，第 3 次 4000。</p>
            </div>
            <div className="wallet-exchange-status">
              <span>{plazaLoading ? "读取广场状态中" : plazaProgressText}</span>
            </div>
            <div className="wallet-exchange-footer">
              <span>本次消耗 {plazaCost} 钻石</span>
              <button
                className="icon-text-button"
                onClick={() => exchange("plaza_craft", 1)}
                disabled={plazaExchangeDisabled}
              >
                {exchanging === "plaza_craft" ? "兑换中" : plazaStatus && !plazaStatus.unlocked ? "未解锁" : "兑换 1 次"}
              </button>
            </div>
          </article>
          <article className="wallet-exchange-card">
            <div>
              <h4><Boxes size={17} /> 购买对象库容量</h4>
              <p>每 100 钻石增加 100 个对象上限，最高 {OBJECT_STORAGE_MAX_LIMIT}。</p>
            </div>
            <label>
              兑换数量
              <input
                type="number"
                min={1}
                max={Math.max(1, storageMaxAmount)}
                value={storageAmount}
                onChange={(event) => setStorageAmount(Number(event.target.value))}
              />
            </label>
            <div className="wallet-exchange-status">
              <span>当前 {currentUser.object_storage_count}/{currentUser.object_storage_limit} · 增加 {storageAdded}</span>
            </div>
            <div className="wallet-exchange-footer">
              <span>消耗 {storageCost} 钻石</span>
              <button
                className="icon-text-button"
                onClick={() => exchange("object_storage", storageAmount)}
                disabled={storageExchangeDisabled}
              >
                {exchanging === "object_storage" ? "兑换中" : storageWouldExceed ? "已达上限" : "兑换容量"}
              </button>
            </div>
          </article>
        </div>
      </section>
      {isAdmin && (
        <section className="admin-tools">
          <h3>兑换码批次</h3>
          <div className="admin-form">
            <input value={batch} onChange={(event) => setBatch(event.target.value)} placeholder="批次名" aria-label="兑换码批次名" />
            <input type="number" value={count} min={1} max={500} onChange={(event) => setCount(Number(event.target.value))} aria-label="生成数量" />
            <input type="number" value={reward} min={1} max={1000000} onChange={(event) => setReward(Number(event.target.value))} aria-label="奖励钻石" />
            <input value={note} onChange={(event) => setNote(event.target.value)} placeholder="批次备注" aria-label="批次备注" />
            <button className="icon-text-button" onClick={createCodes} disabled={creating}>
              <Gift size={16} />
              {creating ? "生成中" : "生成"}
            </button>
          </div>
          <textarea readOnly value={created.join("\n")} aria-label="新生成的兑换码" />
          <div className="admin-filter-row">
            <span className="muted">当前显示最近 {batches.length} 个批次</span>
            <span className="muted">本次生成 {created.length} 个兑换码</span>
            <button className="icon-text-button" onClick={loadAdminBatches} disabled={adminLoading}>
              <RefreshCcw size={16} />
              {adminLoading ? "刷新中" : "刷新批次"}
            </button>
          </div>
          {adminLoading && <LoadingState label="读取批次" />}
          <div className="code-batch-list">
            {!adminLoading && !batches.length && <EmptyState text="暂无批次" />}
            {batches.map((item) => (
              <article className="code-batch-row" key={item.id}>
                <div>
                  <strong>{item.batch}</strong>
                  <p>
                    {item.note || "无备注"} · {item.count} 个 · {item.reward_diamonds} 钻石 ·{" "}
                    {new Date(item.created_at).toLocaleString()}
                  </p>
                </div>
                <span className={item.disabled ? "status-pill danger" : "status-pill"}>{item.disabled ? "已禁用" : "可用"}</span>
              </article>
            ))}
          </div>
        </section>
      )}
    </section>
  );
}
