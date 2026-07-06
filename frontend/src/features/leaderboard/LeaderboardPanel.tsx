import { RefreshCcw } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../../api";
import { EmptyState, LoadingState, errorText, rankedBackgrounds } from "../../shared/common";
import type { BattleMode, LeaderboardEntry, RankedBackground } from "../../types";

export function LeaderboardPanel() {
  const [mode, setMode] = useState<BattleMode>("solo");
  const [background, setBackground] = useState<RankedBackground>("现实");
  const [board, setBoard] = useState<LeaderboardEntry[]>([]);
  const [generatedAt, setGeneratedAt] = useState("");
  const [currentRank, setCurrentRank] = useState<LeaderboardEntry | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  async function reload() {
    setLoading(true);
    setError("");
    try {
      const leaderboard = await api.leaderboardSnapshot(mode, background);
      setBoard(leaderboard.entries);
      setGeneratedAt(leaderboard.generated_at);
      setCurrentRank(leaderboard.current_player ?? null);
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
      .leaderboardSnapshot(mode, background)
      .then((leaderboard) => {
        if (!alive) return;
        setBoard(leaderboard.entries);
        setGeneratedAt(leaderboard.generated_at);
        setCurrentRank(leaderboard.current_player ?? null);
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
  }, [mode, background]);

  return (
    <section className="panel-column leaderboard-page">
      <div className="section-heading">
        <h2>排行榜</h2>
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
        {rankedBackgrounds.map((item) => (
          <button key={item} className={background === item ? "active" : ""} onClick={() => setBackground(item)}>
            {item}
          </button>
        ))}
      </div>
      <p className="muted">神话池不参与ELO排行</p>
      <div className="action-row">
        <button className="icon-text-button" onClick={() => void reload()} disabled={loading}>
          <RefreshCcw size={16} className={loading ? "spin-icon" : ""} />
          {loading ? "读取中" : "重新读取"}
        </button>
        {generatedAt && <span className="muted">更新：{new Date(generatedAt).toLocaleString()}</span>}
      </div>
      {error && <p className="form-error">{error}</p>}
      {currentRank && (
        <div className="current-rank">
          <strong>我的{background}排名 #{currentRank.rank || "-"}</strong>
          <span>{currentRank.elo} · {currentRank.wins}胜 {currentRank.draws}平 {currentRank.losses}负</span>
        </div>
      )}
      {loading && <LoadingState label="刷新榜单" />}
      <div className={loading ? "leaderboard-list refreshing" : "leaderboard-list"}>
        {!loading && !board.length && <EmptyState text="暂无排名" />}
        {board.map((entry) => (
          <div key={entry.user_id} className="rank-row">
            <strong>{entry.rank}</strong>
            <span>{entry.nickname}</span>
            <em>{entry.elo}</em>
            <small>{entry.wins}胜 {entry.draws}平 {entry.losses}负</small>
          </div>
        ))}
      </div>
    </section>
  );
}
