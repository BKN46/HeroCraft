import { LineChart, RefreshCcw, Save, Search, Trash2 } from "lucide-react";
import { type FormEvent, useEffect, useState } from "react";
import { api } from "../../api";
import { objectBanLabel } from "../../gameRules";
import { ADMIN_PAGE_SIZE, EmptyState, LoadingState, craftOperationSymbol, errorText, formatDuration, formatMs } from "../../shared/common";
import type { AdminAudit, AdminMetrics, AdminPlayer, AdminRecipe, GameObject } from "../../types";

export function AdminPanel({ onToast }: { onToast: (message: string) => void }) {
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("all");
  const [dailyTitle, setDailyTitle] = useState("");
  const [dailyDescription, setDailyDescription] = useState("");
  const [dailyGoal, setDailyGoal] = useState("");
  const [dailyConstraints, setDailyConstraints] = useState("");
  const [recipes, setRecipes] = useState<AdminRecipe[]>([]);
  const [recipeTotal, setRecipeTotal] = useState(0);
  const [recipePage, setRecipePage] = useState(0);
  const [playerQuery, setPlayerQuery] = useState("");
  const [players, setPlayers] = useState<AdminPlayer[]>([]);
  const [playerTotal, setPlayerTotal] = useState(0);
  const [playerPage, setPlayerPage] = useState(0);
  const [audits, setAudits] = useState<AdminAudit[]>([]);
  const [metrics, setMetrics] = useState<AdminMetrics | null>(null);
  const [recipesLoading, setRecipesLoading] = useState(false);
  const [playersLoading, setPlayersLoading] = useState(false);
  const [auditsLoading, setAuditsLoading] = useState(false);
  const [metricsLoading, setMetricsLoading] = useState(false);
  const [dailyLoading, setDailyLoading] = useState(false);
  const [dailySaving, setDailySaving] = useState(false);
  const [playerAction, setPlayerAction] = useState<string>("");
  const [objectAction, setObjectAction] = useState<string>("");
  const [diamondInputs, setDiamondInputs] = useState<Record<number, string>>({});
  const [passwordInputs, setPasswordInputs] = useState<Record<number, string>>({});

  async function loadRecipes(page = recipePage) {
    setRecipesLoading(true);
    try {
      const params = new URLSearchParams();
      if (q.trim()) params.set("q", q.trim());
      params.set("status", status);
      params.set("limit", String(ADMIN_PAGE_SIZE));
      params.set("offset", String(page * ADMIN_PAGE_SIZE));
      const response = await api.adminRecipes(`?${params.toString()}`);
      setRecipes(response.items);
      setRecipeTotal(response.total);
      setRecipePage(Math.floor(response.offset / response.limit));
    } catch (err) {
      onToast(errorText(err));
    } finally {
      setRecipesLoading(false);
    }
  }

  useEffect(() => {
    loadAudits();
    loadMetrics();
    loadPlayers(0);
    loadDailyContest();
  }, []);

  useEffect(() => {
    loadRecipes(0);
  }, [status]);

  async function loadPlayers(page = playerPage) {
    setPlayersLoading(true);
    try {
      const params = new URLSearchParams();
      if (playerQuery.trim()) params.set("q", playerQuery.trim());
      params.set("limit", String(ADMIN_PAGE_SIZE));
      params.set("offset", String(page * ADMIN_PAGE_SIZE));
      const response = await api.adminPlayers(`?${params.toString()}`);
      setPlayers(response.items);
      setPlayerTotal(response.total);
      setPlayerPage(Math.floor(response.offset / response.limit));
    } catch (err) {
      onToast(errorText(err));
    } finally {
      setPlayersLoading(false);
    }
  }

  function updatePlayerRow(nextPlayer: AdminPlayer) {
    setPlayers((items) => items.map((item) => (item.id === nextPlayer.id ? nextPlayer : item)));
  }

  async function addPlayerDiamonds(player: AdminPlayer) {
    const amount = Number(diamondInputs[player.id] || "0");
    if (!Number.isInteger(amount) || amount <= 0) {
      onToast("请输入正整数钻石数量");
      return;
    }
    setPlayerAction(`diamonds:${player.id}`);
    try {
      const response = await api.adminAddPlayerDiamonds(player.id, amount);
      updatePlayerRow(response.player);
      setDiamondInputs((items) => ({ ...items, [player.id]: "" }));
      await loadAudits();
      onToast(`已给 ${player.nickname} 增加 ${amount} 钻石`);
    } catch (err) {
      onToast(errorText(err));
    } finally {
      setPlayerAction("");
    }
  }

  async function resetPlayerPassword(player: AdminPlayer) {
    const newPassword = passwordInputs[player.id] ?? "";
    if (newPassword.length < 8) {
      onToast("新密码至少 8 位");
      return;
    }
    if (!window.confirm(`确认重置 ${player.nickname} 的密码？`)) return;
    setPlayerAction(`password:${player.id}`);
    try {
      const response = await api.adminResetPlayerPassword(player.id, newPassword);
      updatePlayerRow(response.player);
      setPasswordInputs((items) => ({ ...items, [player.id]: "" }));
      await loadAudits();
      onToast(`已重置 ${player.nickname} 的密码`);
    } catch (err) {
      onToast(errorText(err));
    } finally {
      setPlayerAction("");
    }
  }

  function updateObjectInRecipes(nextObject: GameObject) {
    setRecipes((items) =>
      items.map((recipe) => ({
        ...recipe,
        ingredient_a: recipe.ingredient_a.id === nextObject.id ? nextObject : recipe.ingredient_a,
        ingredient_b: recipe.ingredient_b.id === nextObject.id ? nextObject : recipe.ingredient_b,
        result: recipe.result?.id === nextObject.id ? nextObject : recipe.result
      }))
    );
  }

  async function setObjectBan(object: GameObject, banned: boolean) {
    let reason: string | null = object.ban_reason ?? null;
    if (banned) {
      const input = window.prompt(`封禁 ${object.name} 的原因`, object.ban_reason ?? "");
      if (input === null) return;
      reason = input.trim() || null;
    } else if (!window.confirm(`确认解封 ${object.name}？`)) {
      return;
    }
    setObjectAction(`ban:${object.id}`);
    try {
      const updated = await api.adminUpdateObject(object.id, { is_banned: banned, ban_reason: reason });
      updateObjectInRecipes(updated);
      await loadAudits();
      onToast(`${object.name} 已${banned ? "封禁" : "解封"}`);
    } catch (err) {
      onToast(errorText(err));
    } finally {
      setObjectAction("");
    }
  }

  async function loadAudits() {
    setAuditsLoading(true);
    try {
      const response = await api.adminAudits();
      setAudits(response.items);
    } catch (err) {
      onToast(errorText(err));
    } finally {
      setAuditsLoading(false);
    }
  }

  async function loadMetrics() {
    setMetricsLoading(true);
    try {
      setMetrics(await api.adminMetrics());
    } catch (err) {
      onToast(errorText(err));
    } finally {
      setMetricsLoading(false);
    }
  }

  async function loadDailyContest() {
    setDailyLoading(true);
    try {
      const response = await api.dailyContestToday();
      setDailyTitle(response.contest.title);
      setDailyDescription(response.contest.description);
      setDailyGoal(response.contest.judging_goal);
      setDailyConstraints(response.contest.constraints.join("\n"));
    } catch (err) {
      onToast(errorText(err));
    } finally {
      setDailyLoading(false);
    }
  }

  async function saveDailyContest(event: FormEvent) {
    event.preventDefault();
    const constraints = dailyConstraints
      .split("\n")
      .map((item) => item.trim())
      .filter(Boolean);
    if (constraints.length < 2 || constraints.length > 4) {
      onToast("限制条件需要 2 到 4 条");
      return;
    }
    setDailySaving(true);
    try {
      const response = await api.adminUpdateDailyContest({
        title: dailyTitle.trim(),
        description: dailyDescription.trim(),
        judging_goal: dailyGoal.trim(),
        constraints
      });
      setDailyTitle(response.contest.title);
      setDailyDescription(response.contest.description);
      setDailyGoal(response.contest.judging_goal);
      setDailyConstraints(response.contest.constraints.join("\n"));
      await loadAudits();
      onToast(`日赛主题已更新，已清空 ${response.cleared_submissions} 条提交`);
    } catch (err) {
      onToast(errorText(err));
    } finally {
      setDailySaving(false);
    }
  }

  const recipePageCount = Math.max(1, Math.ceil(recipeTotal / ADMIN_PAGE_SIZE));
  const playerPageCount = Math.max(1, Math.ceil(playerTotal / ADMIN_PAGE_SIZE));
  const renderAdminObjectLabel = (object: GameObject | null | undefined) =>
    object ? `${object.emoji} ${object.name}${object.is_banned ? "（已封禁）" : ""}` : "未设置";
  const renderAdminObjectAction = (object: GameObject | null | undefined) =>
    object ? (
      <button className={object.is_banned ? "text-button compact-action" : "danger-button subtle"} onClick={() => void setObjectBan(object, !object.is_banned)} disabled={!!objectAction}>
        {objectAction === `ban:${object.id}` ? "处理中" : object.is_banned ? "解封" : "封禁"}
      </button>
    ) : null;

  return (
    <section className="panel-column">
      <div className="section-heading">
        <h2>管理员后台</h2>
        <div className="search-box compact">
          <Search size={17} />
          <input value={q} onChange={(event) => setQ(event.target.value)} placeholder="材料或结果" aria-label="搜索材料或结果" />
          <button
            className="search-clear-button"
            onClick={() => setQ("")}
            disabled={!q}
            title="清空搜索"
            aria-label="清空搜索"
          >
            <Trash2 size={14} />
          </button>
          <button onClick={() => loadRecipes(0)} disabled={recipesLoading}>{recipesLoading ? "查询中" : "查询"}</button>
        </div>
      </div>
      <div className="admin-filter-row">
        <select value={status} onChange={(event) => setStatus(event.target.value)} aria-label="配方状态">
          <option value="all">全部配方</option>
          <option value="success">成功</option>
          <option value="failed">失败</option>
        </select>
        <span className="muted">共 {recipeTotal} 条</span>
        <div className="pager">
          <button onClick={() => loadRecipes(recipePage - 1)} disabled={recipesLoading || recipePage <= 0}>上一页</button>
          <span>{recipePage + 1}/{recipePageCount}</span>
          <button onClick={() => loadRecipes(recipePage + 1)} disabled={recipesLoading || recipePage + 1 >= recipePageCount}>下一页</button>
        </div>
      </div>
      <div className="recipe-admin-list">
        {recipesLoading && <LoadingState label="读取配方" />}
        {!recipesLoading && !recipes.length && <EmptyState text="暂无配方" />}
        {recipes.map((recipe) => (
          <article className="recipe-admin-row" key={recipe.id}>
            <div>
              <strong>
                {renderAdminObjectLabel(recipe.ingredient_a)} {craftOperationSymbol(recipe.operation)} {renderAdminObjectLabel(recipe.ingredient_b)}
              </strong>
              <p>
                {recipe.failed
                  ? `失败：${recipe.failure_reason ?? "无原因"}`
                  : `产物：${renderAdminObjectLabel(recipe.result)}`}
              </p>
              {[recipe.ingredient_a, recipe.ingredient_b, recipe.result].some((object) => object?.is_banned) && (
                <p className="form-error">
                  {[recipe.ingredient_a, recipe.ingredient_b, recipe.result].filter((object): object is GameObject => Boolean(object?.is_banned)).map(objectBanLabel).join("；")}
                </p>
              )}
              <small>耗时 {recipe.llm_latency_ms ?? 0}ms · #{recipe.id}</small>
              <div className="admin-object-actions">
                {renderAdminObjectAction(recipe.ingredient_a)}
                {renderAdminObjectAction(recipe.ingredient_b)}
                {renderAdminObjectAction(recipe.result)}
              </div>
            </div>
          </article>
        ))}
      </div>
      <section className="admin-subsection">
        <div className="section-heading">
          <h3>日赛主题</h3>
          <button className="icon-text-button" onClick={loadDailyContest} disabled={dailyLoading || dailySaving}>
            <RefreshCcw size={16} />
            {dailyLoading ? "读取中" : "读取今日"}
          </button>
        </div>
        <form className="admin-daily-form" onSubmit={saveDailyContest}>
          <label>
            主题标题
            <input value={dailyTitle} onChange={(event) => setDailyTitle(event.target.value)} minLength={1} maxLength={80} required disabled={dailyLoading || dailySaving} />
          </label>
          <label>
            主题描述
            <textarea value={dailyDescription} onChange={(event) => setDailyDescription(event.target.value)} minLength={1} maxLength={240} required disabled={dailyLoading || dailySaving} />
          </label>
          <label>
            评判目标
            <input value={dailyGoal} onChange={(event) => setDailyGoal(event.target.value)} minLength={1} maxLength={160} required disabled={dailyLoading || dailySaving} />
          </label>
          <label>
            限制条件，每行一条，2 到 4 条
            <textarea value={dailyConstraints} onChange={(event) => setDailyConstraints(event.target.value)} required disabled={dailyLoading || dailySaving} />
          </label>
          <p className="muted">保存后会清空今日前五榜单和所有玩家今日提交记录，所有玩家恢复 3 次日赛提交机会。</p>
          <button className="primary-button" disabled={dailyLoading || dailySaving || !dailyTitle.trim() || !dailyDescription.trim() || !dailyGoal.trim()}>
            <Save size={18} />
            {dailySaving ? "保存中" : "保存并重置日赛"}
          </button>
        </form>
      </section>
      <section className="admin-subsection">
        <div className="section-heading">
          <h3>玩家管理</h3>
          <div className="search-box compact">
            <Search size={17} />
            <input value={playerQuery} onChange={(event) => setPlayerQuery(event.target.value)} placeholder="登录名或昵称" aria-label="搜索玩家" />
            <button
              className="search-clear-button"
              onClick={() => setPlayerQuery("")}
              disabled={!playerQuery}
              title="清空搜索"
              aria-label="清空搜索"
            >
              <Trash2 size={14} />
            </button>
            <button onClick={() => loadPlayers(0)} disabled={playersLoading}>{playersLoading ? "查询中" : "查询"}</button>
          </div>
        </div>
        <div className="admin-filter-row">
          <span className="muted">共 {playerTotal} 人</span>
          <span className="muted">每页 {ADMIN_PAGE_SIZE}</span>
          <div className="pager">
            <button onClick={() => loadPlayers(playerPage - 1)} disabled={playersLoading || playerPage <= 0}>上一页</button>
            <span>{playerPage + 1}/{playerPageCount}</span>
            <button onClick={() => loadPlayers(playerPage + 1)} disabled={playersLoading || playerPage + 1 >= playerPageCount}>下一页</button>
          </div>
        </div>
        <div className="admin-player-list">
          {playersLoading && <LoadingState label="读取玩家" />}
          {!playersLoading && !players.length && <EmptyState text="输入关键词或翻页查看玩家" />}
          {players.map((player) => (
            <article className="admin-player-row" key={player.id}>
              <div className="admin-player-summary">
                <strong>{player.nickname}</strong>
                <span>{player.login}</span>
                <em>{player.is_admin ? "管理员" : player.is_banned ? "受限" : "玩家"}</em>
              </div>
              <small>钻石 {player.diamonds} · 体力 {player.stamina}/{player.stamina_max} · 挑战 {player.battle_chances}</small>
              <small>{player.discovered_count} 发现 · {player.battle_count} 战斗</small>
              <small>
                最后登录 {player.last_login_at ? new Date(player.last_login_at).toLocaleString() : "未记录"} · IP {player.last_login_ip || "未记录"}
              </small>
              <div className="admin-player-actions">
                <label>
                  加钻石
                  <input
                    inputMode="numeric"
                    min={1}
                    type="number"
                    value={diamondInputs[player.id] ?? ""}
                    onChange={(event) => setDiamondInputs((items) => ({ ...items, [player.id]: event.target.value }))}
                    placeholder="数量"
                  />
                </label>
                <button
                  onClick={() => void addPlayerDiamonds(player)}
                  disabled={!!playerAction || !diamondInputs[player.id]}
                >
                  {playerAction === `diamonds:${player.id}` ? "处理中" : "增加"}
                </button>
                <label>
                  新密码
                  <input
                    type="password"
                    value={passwordInputs[player.id] ?? ""}
                    onChange={(event) => setPasswordInputs((items) => ({ ...items, [player.id]: event.target.value }))}
                    placeholder="至少8位"
                  />
                </label>
                <button
                  onClick={() => void resetPlayerPassword(player)}
                  disabled={!!playerAction || (passwordInputs[player.id] ?? "").length < 8}
                >
                  {playerAction === `password:${player.id}` ? "处理中" : "重置密码"}
                </button>
              </div>
            </article>
          ))}
        </div>
      </section>
      <section className="admin-subsection">
        <div className="section-heading">
          <h3>运行指标</h3>
          <button className="icon-text-button" onClick={loadMetrics} disabled={metricsLoading}>
            <RefreshCcw size={16} />
            {metricsLoading ? "刷新中" : "刷新"}
          </button>
        </div>
        {metricsLoading ? (
          <LoadingState label="读取指标" />
        ) : metrics ? (
          <div className="metrics-grid">
            <article className="metric-card">
              <LineChart size={18} />
              <strong>{formatDuration(metrics.uptime_seconds)}</strong>
              <span>启动 {new Date(metrics.started_at).toLocaleString()}</span>
            </article>
            {Object.entries(metrics.counters).map(([name, value]) => (
              <article className="metric-card" key={name}>
                <LineChart size={18} />
                <strong>{value}</strong>
                <span>{name}</span>
              </article>
            ))}
            {Object.entries(metrics.timers).map(([name, value]) => (
              <article className="metric-card" key={name}>
                <LineChart size={18} />
                <strong>{formatMs(value.avg_ms)}</strong>
                <span>
                  {name} · {value.count} 次 · 峰值 {formatMs(value.max_ms)}
                </span>
              </article>
            ))}
          </div>
        ) : (
          <EmptyState text="暂无指标" />
        )}
      </section>
      <section className="admin-subsection">
        <div className="section-heading">
          <h3>审计日志</h3>
          <button className="icon-text-button" onClick={loadAudits} disabled={auditsLoading}>
            <RefreshCcw size={16} />
            {auditsLoading ? "刷新中" : "刷新"}
          </button>
        </div>
        <div className="audit-list">
          {auditsLoading && <LoadingState label="读取审计" />}
          {!auditsLoading && !audits.length && <EmptyState text="暂无审计日志" />}
          {audits.map((audit) => (
            <article className="audit-row" key={audit.id}>
              <strong>{audit.action}</strong>
              <span>{audit.target}</span>
              <small>{audit.admin_nickname ?? (audit.admin_user_id ? `#${audit.admin_user_id}` : "系统")} · {new Date(audit.created_at).toLocaleString()}</small>
              <details>
                <summary>详情</summary>
                <pre>{audit.detail_json}</pre>
              </details>
            </article>
          ))}
        </div>
      </section>
    </section>
  );
}
