import { ChevronRight, RefreshCcw, Swords } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../../api";
import { EmptyState, LoadingState, errorText, formatUtc8DateTime } from "../../shared/common";
import type { Battle, BattleMode, BattleSnapshot, User } from "../../types";

export function battleResultLabel(battle: Pick<Battle, "winner_user_id">, viewerId?: number, compact = false) {
  if (battle.winner_user_id == null) return compact ? "平" : "平局";
  if (viewerId == null) return compact ? "胜负" : "已决胜负";
  return battle.winner_user_id === viewerId ? (compact ? "胜" : "胜利") : (compact ? "负" : "落败");
}

export function battleOpponentNickname(
  battle: Pick<Battle, "attacker_id" | "attacker_nickname" | "defender_id" | "defender_nickname">,
  viewerId?: number
) {
  if (viewerId === battle.attacker_id) return battle.defender_nickname || `玩家#${battle.defender_id}`;
  if (viewerId === battle.defender_id) return battle.attacker_nickname || `玩家#${battle.attacker_id}`;
  return battle.defender_nickname || battle.attacker_nickname || "未知对手";
}

export function battleBillingText(
  battle: Pick<Battle, "payment_method" | "llm_total_tokens" | "diamond_cost">
) {
  if (battle.payment_method !== "diamonds") return "";
  return `钻石挑战 · ${battle.llm_total_tokens.toLocaleString()} tokens · ${battle.diamond_cost} 钻石`;
}

export function BattleSnapshotView({ title, snapshot }: { title: string; snapshot?: BattleSnapshot | null }) {
  if (!snapshot) return null;
  return (
    <div className="snapshot-block">
      <h4>{title}</h4>
      <div className="snapshot-members">
        {snapshot.members.map((member, index) => (
          <div className="snapshot-member" key={`${title}-${index}`}>
            <strong>
              {member.character?.emoji ?? "?"} {member.character?.name ?? "未知生物"}
            </strong>
            <span>
              {member.equipment.length
                ? member.equipment.map((item) => `${item.emoji ?? ""}${item.name ?? "装备"}`).join(" · ")
                : "无装备"}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}

export function BattleResultDetail({ battle, viewerId }: { battle: Battle; viewerId?: number }) {
  return (
    <article className="battle-result">
      <h3>{battleResultLabel(battle, viewerId)}</h3>
      <p className="battle-result-meta">
        对手昵称：{battleOpponentNickname(battle, viewerId)} · 挑战时间：{formatUtc8DateTime(battle.created_at)} UTC+8
      </p>
      <p>{battle.environment} · {battle.weather} · {battle.background_pool ? `${battle.background_pool}池` : "旧战斗"}</p>
      {battleBillingText(battle) && <p className="battle-billing-meta">{battleBillingText(battle)}</p>}
      <p>{battle.summary}</p>
      {battle.llm_latency_ms != null && <p className="muted">判定耗时 {battle.llm_latency_ms}ms</p>}
      {battle.attacker_elo_before != null ? (
        <p>
          ELO {battle.attacker_elo_before} → {battle.attacker_elo_after}
        </p>
      ) : (
        <p className="muted">不计ELO</p>
      )}
      <BattleTrophyNotice battle={battle} viewerId={viewerId} />
      <div className="battle-snapshots">
        <BattleSnapshotView title="挑战方" snapshot={battle.attacker_snapshot} />
        <BattleSnapshotView title="防守方" snapshot={battle.defender_snapshot} />
      </div>
    </article>
  );
}


export function BattlePanel({
  currentUser,
  onUserChanged,
  onObjectsRefresh
}: {
  currentUser: User;
  onUserChanged: () => Promise<void>;
  onObjectsRefresh: () => Promise<void>;
}) {
  const [mode, setMode] = useState<BattleMode>("solo");
  const [battleType, setBattleType] = useState<"casual" | "ranked">("casual");
  const [battle, setBattle] = useState<Battle | null>(null);
  const [history, setHistory] = useState<Battle[]>([]);
  const [loading, setLoading] = useState(true);
  const [starting, setStarting] = useState(false);
  const [openingBattleId, setOpeningBattleId] = useState<number | null>(null);
  const [error, setError] = useState("");

  async function reload() {
    setLoading(true);
    setError("");
    try {
      const battles = await api.battles();
      setHistory(battles);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    let alive = true;
    setLoading(true);
    setError("");
    api
      .battles()
      .then((battles) => {
        if (!alive) return;
        setHistory(battles);
      })
      .catch((err) => {
        if (alive) setError(errorText(err));
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, []);

  async function start() {
    setStarting(true);
    setError("");
    try {
      const result = await api.startBattle(mode, battleType);
      setBattle(result);
      await Promise.all([
        onUserChanged(),
        result.trophy?.status === "granted" ? onObjectsRefresh().catch(() => undefined) : Promise.resolve()
      ]);
      await reload();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setStarting(false);
    }
  }

  async function openBattleDetail(battleId: number) {
    setOpeningBattleId(battleId);
    setError("");
    try {
      setBattle(await api.battleDetail(battleId));
    } catch (err) {
      setError(errorText(err));
    } finally {
      setOpeningBattleId(null);
    }
  }

  return (
    <section className="panel-column">
      <div className="section-heading">
        <h2>异步战斗</h2>
        <div className="segmented">
          <button className={mode === "solo" ? "active" : ""} onClick={() => setMode("solo")}>
            Solo
          </button>
          <button className={mode === "team" ? "active" : ""} onClick={() => setMode("team")}>
            小队
          </button>
        </div>
      </div>
      <div className="segmented wide">
        <button className={battleType === "casual" ? "active" : ""} onClick={() => setBattleType("casual")}>
          休闲
        </button>
        <button className={battleType === "ranked" ? "active" : ""} onClick={() => setBattleType("ranked")}>
          竞技
        </button>
      </div>
      {error && <p className="form-error">{error}</p>}
      <button className="primary-button" onClick={start} disabled={starting || currentUser.battle_chances <= 0}>
        <Swords size={18} />
        {starting ? "匹配中" : "开始匹配"}
      </button>
      {battle && <BattleResultDetail battle={battle} viewerId={currentUser.id} />}
      <section className="battle-history-panel">
        <div className="section-heading">
          <h3>战斗日志</h3>
          <button className="icon-button" onClick={() => void reload()} disabled={loading} title="刷新战斗日志" aria-label="刷新战斗日志">
            <RefreshCcw size={17} className={loading ? "spin-icon" : ""} />
          </button>
        </div>
        {loading && <LoadingState label="读取战斗日志" />}
        <div className="history-list">
          {!loading && !history.length && <EmptyState text="暂无战斗日志" />}
          {history.slice(0, 8).map((item) => (
            <button
              className={battle?.id === item.id ? "battle-history-row active" : "battle-history-row"}
              key={item.id}
              onClick={() => void openBattleDetail(item.id)}
              disabled={openingBattleId !== null}
              aria-label={`查看战斗 ${item.id} 详情`}
            >
              <span className="battle-history-main">
                <span>
                  #{item.id} {item.mode} · {item.background_pool ? `${item.background_pool}池` : "旧战斗"} ·{" "}
                  {battleResultLabel(item, currentUser.id, true)}
                </span>
                <span className="battle-history-meta">
                  对手昵称：{battleOpponentNickname(item, currentUser.id)} · 挑战时间：{formatUtc8DateTime(item.created_at)} UTC+8
                </span>
                {battleBillingText(item) && <span className="battle-history-meta">{battleBillingText(item)}</span>}
                <BattleTrophySummary battle={item} viewerId={currentUser.id} />
              </span>
              <small>{openingBattleId === item.id ? "读取中" : "查看详情"}</small>
              <ChevronRight size={16} />
            </button>
          ))}
        </div>
      </section>
    </section>
  );
}

export function BattleTrophySummary({ battle, viewerId }: { battle: Battle; viewerId?: number }) {
  const trophy = battle.trophy;
  if (battle.battle_type !== "ranked" || !trophy || trophy.status === "not_applicable") return null;
  if (trophy.status === "granted" && trophy.object) {
    const label = viewerId === battle.attacker_id ? "战利品" : "挑战方战利品";
    return (
      <span className="battle-history-trophy">
        {label}：{trophy.object.emoji} {trophy.object.name}
      </span>
    );
  }
  if (trophy.status === "no_candidate" && battle.winner_user_id === battle.attacker_id) {
    return <span className="battle-history-trophy muted">未获得战利品</span>;
  }
  return null;
}

export function BattleTrophyNotice({ battle, viewerId }: { battle: Battle; viewerId?: number }) {
  const trophy = battle.trophy;
  if (battle.battle_type !== "ranked" || !trophy || trophy.status === "not_applicable") return null;
  if (trophy.status === "granted" && trophy.object) {
    const label =
      viewerId === battle.attacker_id
        ? "获得战利品"
        : viewerId === battle.defender_id
          ? "挑战方获得战利品（你的对象不会被移除）"
          : "挑战方获得战利品";
    return (
      <p className="trophy-notice success">
        {label}：{trophy.object.emoji} {trophy.object.name}
      </p>
    );
  }
  if (trophy.status === "no_candidate") {
    return (
      <p className="trophy-notice muted">
        {viewerId === battle.attacker_id ? "对手没有你未拥有的对象，未获得战利品" : trophy.reason ?? "未获得战利品"}
      </p>
    );
  }
  return null;
}
