import { ChevronRight, Hammer, RefreshCcw, Swords } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../../api";
import { EmptyState, LoadingState, errorText, formatUtc8DateTime } from "../../shared/common";
import type { Battle, BattleMode, BattleScene, BattleSnapshot, SceneLeaderboardResponse, User } from "../../types";
import { SceneCarousel } from "./SceneCarousel";
import { BattleImagePanel } from "./BattleImagePanel";
import { SceneWorkshop } from "./SceneWorkshop";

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

export function battleTrophyText(battle: Pick<Battle, "attacker_id" | "trophy">, viewerId?: number) {
  if (viewerId !== battle.attacker_id || !battle.trophy) return "";
  if (battle.trophy.status === "granted" && battle.trophy.object) {
    return `复制对象 +${battle.trophy.object.emoji} ${battle.trophy.object.name}`;
  }
  if (battle.trophy.status === "no_candidate") {
    return battle.trophy.reason ?? "对手没有你未拥有的对象，未获得战利品";
  }
  return "";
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

export function BattleResultDetail({
  battle,
  viewerId,
  diamonds = 0,
  onUserChanged
}: {
  battle: Battle;
  viewerId?: number;
  diamonds?: number;
  onUserChanged?: () => Promise<void>;
}) {
  const sceneLabel = battle.scene ? `${battle.scene.icon} ${battle.scene.title}` : battle.background_pool ? `${battle.background_pool}池` : "旧战斗";
  const trophyText = battleTrophyText(battle, viewerId);
  return (
    <article className="battle-result">
      <h3>{battleResultLabel(battle, viewerId)}</h3>
      <p className="battle-result-meta">
        对手昵称：{battleOpponentNickname(battle, viewerId)} · 挑战时间：{formatUtc8DateTime(battle.created_at)} UTC+8
      </p>
      <p>{battle.environment} · {battle.weather} · {sceneLabel}</p>
      {battleBillingText(battle) && <p className="battle-billing-meta">{battleBillingText(battle)}</p>}
      <p>{battle.summary}</p>
      {battle.llm_latency_ms != null && <p className="muted">判定耗时 {battle.llm_latency_ms}ms</p>}
      {battle.wish_points_awarded > 0 && battle.winner_user_id === viewerId && (
        <p className="trophy-notice success">许愿值 +{battle.wish_points_awarded}</p>
      )}
      {trophyText && (
        <p className={battle.trophy?.status === "granted" ? "trophy-notice success" : "trophy-notice"}>{trophyText}</p>
      )}
      <div className="battle-snapshots">
        <BattleSnapshotView title="挑战方" snapshot={battle.attacker_snapshot} />
        <BattleSnapshotView title="防守方" snapshot={battle.defender_snapshot} />
      </div>
      <BattleImagePanel battle={battle} diamonds={diamonds} onUserChanged={onUserChanged} />
    </article>
  );
}

function SceneLeaderboardPanel({
  leaderboard,
  currentUserId,
  onRefresh
}: {
  leaderboard: SceneLeaderboardResponse;
  currentUserId: number;
  onRefresh: () => Promise<void>;
}) {
  return (
    <section className="scene-leaderboard-panel">
      <div className="section-heading">
        <h3>{leaderboard.scene.icon} 场景胜场 TOP10</h3>
        <button className="icon-button" onClick={() => void onRefresh()} title="刷新场景胜场榜" aria-label="刷新场景胜场榜">
          <RefreshCcw size={16} />
        </button>
      </div>
      <div className="leaderboard-mini-list">
        {!leaderboard.entries.length && <EmptyState text="暂无胜场记录" />}
        {leaderboard.entries.map((entry) => (
          <div className={entry.user_id === currentUserId ? "rank-row current" : "rank-row"} key={entry.user_id}>
            <strong>{entry.rank}</strong>
            <span>{entry.nickname}</span>
            <em>{entry.wins}胜</em>
          </div>
        ))}
      </div>
      <p className="muted">
        更新：{new Date(leaderboard.generated_at).toLocaleString()}
        {leaderboard.current_player ? ` · 我的胜场 ${leaderboard.current_player.wins}` : ""}
      </p>
    </section>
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
  const [scenes, setScenes] = useState<BattleScene[]>([]);
  const [sceneId, setSceneId] = useState("casual");
  const [leaderboard, setLeaderboard] = useState<SceneLeaderboardResponse | null>(null);
  const [battle, setBattle] = useState<Battle | null>(null);
  const [history, setHistory] = useState<Battle[]>([]);
  const [loading, setLoading] = useState(true);
  const [starting, setStarting] = useState(false);
  const [openingBattleId, setOpeningBattleId] = useState<number | null>(null);
  const [workshopOpen, setWorkshopOpen] = useState(false);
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

  async function reloadLeaderboard(nextSceneId = sceneId) {
    try {
      setLeaderboard(await api.sceneLeaderboard(nextSceneId));
    } catch {
      setLeaderboard(null);
    }
  }

  async function reloadScenes() {
    const rows = await api.battleScenes();
    setScenes(rows);
    setSceneId((current) => rows.some((item) => item.id === current) ? current : rows[0]?.id ?? "casual");
  }

  useEffect(() => {
    let alive = true;
    setLoading(true);
    setError("");
    Promise.all([api.battleScenes(), api.battles()])
      .then(([sceneRows, battles]) => {
        if (!alive) return;
        setScenes(sceneRows);
        const nextSceneId = sceneRows.some((item) => item.id === sceneId) ? sceneId : sceneRows[0]?.id ?? "casual";
        setSceneId(nextSceneId);
        setHistory(battles);
        void reloadLeaderboard(nextSceneId);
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

  useEffect(() => {
    if (!scenes.length) return;
    void reloadLeaderboard(sceneId);
  }, [sceneId, scenes.length]);

  async function start() {
    setStarting(true);
    setError("");
    try {
      const result = await api.startBattle(mode, sceneId);
      setBattle(result);
      await Promise.all([
        onUserChanged(),
        result.trophy?.status === "granted" ? onObjectsRefresh().catch(() => undefined) : Promise.resolve()
      ]);
      await reload();
      await reloadLeaderboard(sceneId);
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
        <div className="battle-heading-actions">
          <button className="icon-text-button" onClick={() => setWorkshopOpen(true)}><Hammer size={16} />场景工坊</button>
          <div className="segmented">
            <button className={mode === "solo" ? "active" : ""} onClick={() => setMode("solo")}>
              Solo
            </button>
            <button className={mode === "team" ? "active" : ""} onClick={() => setMode("team")}>
              小队
            </button>
          </div>
        </div>
      </div>
      <SceneCarousel scenes={scenes} selectedId={sceneId} onSelect={setSceneId} />
      {error && <p className="form-error">{error}</p>}
      <button className="primary-button" onClick={start} disabled={starting || currentUser.battle_chances <= 0}>
        <Swords size={18} />
        {starting ? "匹配中" : "开始匹配"}
      </button>
      {leaderboard && <SceneLeaderboardPanel leaderboard={leaderboard} currentUserId={currentUser.id} onRefresh={() => reloadLeaderboard(sceneId)} />}
      {battle && <BattleResultDetail battle={battle} viewerId={currentUser.id} diamonds={currentUser.diamonds} onUserChanged={onUserChanged} />}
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
          {history.slice(0, 8).map((item) => {
            const trophyText = battleTrophyText(item, currentUser.id);
            return (
              <button
                className={battle?.id === item.id ? "battle-history-row active" : "battle-history-row"}
                key={item.id}
                onClick={() => void openBattleDetail(item.id)}
                disabled={openingBattleId !== null}
                aria-label={`查看战斗 ${item.id} 详情`}
              >
                <span className="battle-history-main">
                  <span>
                    #{item.id} {item.mode} · {item.scene ? `${item.scene.icon} ${item.scene.title}` : item.background_pool ? `${item.background_pool}池` : "旧战斗"} ·{" "}
                    {battleResultLabel(item, currentUser.id, true)}
                  </span>
                  <span className="battle-history-meta">
                    对手昵称：{battleOpponentNickname(item, currentUser.id)} · 挑战时间：{formatUtc8DateTime(item.created_at)} UTC+8
                  </span>
                  {battleBillingText(item) && <span className="battle-history-meta">{battleBillingText(item)}</span>}
                  {item.wish_points_awarded > 0 && item.winner_user_id === currentUser.id && (
                    <span className="battle-history-trophy">许愿值 +{item.wish_points_awarded}</span>
                  )}
                  {trophyText && <span className="battle-history-trophy">{trophyText}</span>}
                </span>
                <small>{openingBattleId === item.id ? "读取中" : "查看详情"}</small>
                <ChevronRight size={16} />
              </button>
            );
          })}
        </div>
      </section>
      {workshopOpen && (
        <SceneWorkshop
          diamonds={currentUser.diamonds}
          onClose={() => setWorkshopOpen(false)}
          onChanged={reloadScenes}
          onUserChanged={onUserChanged}
        />
      )}
    </section>
  );
}
