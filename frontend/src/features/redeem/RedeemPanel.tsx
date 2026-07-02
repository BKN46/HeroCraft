import { FlaskConical, Gamepad2, Gift, RefreshCcw } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../../api";
import { EmptyState, LoadingState, errorText } from "../../shared/common";
import type { AdminCodeBatch, User } from "../../types";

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
  onWalletChanged: (patch: Pick<User, "diamonds" | "stamina" | "stamina_max" | "battle_chances"> & { stamina_next_recovery_at?: string | null }) => void;
  currentUser: User;
}) {
  const [code, setCode] = useState("");
  const [batch, setBatch] = useState("launch");
  const [count, setCount] = useState(10);
  const [reward, setReward] = useState(3000);
  const [staminaAmount, setStaminaAmount] = useState(1);
  const [chanceAmount, setChanceAmount] = useState(1);
  const [note, setNote] = useState("");
  const [created, setCreated] = useState<string[]>([]);
  const [batches, setBatches] = useState<AdminCodeBatch[]>([]);
  const [redeeming, setRedeeming] = useState(false);
  const [creating, setCreating] = useState(false);
  const [exchanging, setExchanging] = useState("");
  const [adminLoading, setAdminLoading] = useState(false);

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

  async function exchange(target: "stamina" | "battle_chance", amount: number) {
    setExchanging(target);
    try {
      const result = await api.exchangeWallet(target, amount);
      onWalletChanged({
        diamonds: result.diamonds,
        stamina: result.stamina,
        stamina_max: result.stamina_max,
        stamina_next_recovery_at: result.stamina_next_recovery_at,
        battle_chances: result.battle_chances
      });
      void onUserChanged().catch(() => undefined);
      onToast(target === "stamina" ? "体力兑换完成" : "挑战次数兑换完成");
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

  useEffect(() => {
    loadAdminBatches();
  }, [isAdmin]);

  const staminaCost = staminaAmount * 100;
  const chanceCost = chanceAmount * 1000;
  const staminaWouldExceed = currentUser.stamina + staminaAmount > currentUser.stamina_max;
  const staminaExchangeDisabled = !!exchanging || staminaAmount <= 0 || staminaWouldExceed || currentUser.diamonds < staminaCost;
  const chanceExchangeDisabled = !!exchanging || chanceAmount <= 0 || currentUser.diamonds < chanceCost;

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
          <span><strong>{currentUser.stamina}/{currentUser.stamina_max}</strong> 体力</span>
          <span><strong>{currentUser.battle_chances}</strong> 挑战次数</span>
        </div>
        <div className="wallet-exchange-grid">
          <article className="wallet-exchange-card">
            <div>
              <h4><FlaskConical size={17} /> 购买体力</h4>
              <p>每 100 钻石兑换 1 点体力，体力不能超过上限 {currentUser.stamina_max}。</p>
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

