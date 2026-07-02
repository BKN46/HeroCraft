import { RefreshCcw, Search, Trophy } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { api, isAbortError, type ApiRequestOptions } from "../../api";
import { filterObjectsForDailyContest, inferDailyContestPrefilter, type ObjectBackgroundFilter } from "../../gameRules";
import { EmptyState, LoadingState, dailyBackgroundFilters, errorText, typeFilterTabs, typeLabels } from "../../shared/common";
import type { DailyContestSubmission, DailyContestTodayResponse, GameObject, ObjectType } from "../../types";

export function DailyContestPanel({
  objects,
  onToast
}: {
  objects: GameObject[];
  onToast: (message: string) => void;
}) {
  const [contest, setContest] = useState<DailyContestTodayResponse | null>(null);
  const [query, setQuery] = useState("");
  const [typeFilter, setTypeFilter] = useState<ObjectType | "all">("all");
  const [backgroundFilter, setBackgroundFilter] = useState<ObjectBackgroundFilter>("all");
  const [excludeMythic, setExcludeMythic] = useState(false);
  const [useThemePrefilter, setUseThemePrefilter] = useState(true);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [lastSubmission, setLastSubmission] = useState<DailyContestSubmission | null>(null);
  const selectedObject = useMemo(() => objects.find((object) => object.id === selectedId) ?? null, [objects, selectedId]);
  const themePrefilter = useMemo(() => {
    if (!contest) return { type: "all" as const, excludedTypes: [], background: "all" as const, excludeMythic: false };
    return inferDailyContestPrefilter([
      contest.contest.title,
      contest.contest.description,
      contest.contest.judging_goal,
      ...contest.contest.constraints
    ].join(" "));
  }, [contest]);
  const dailyFilteredObjects = useMemo(() => {
    const effectiveType = useThemePrefilter && themePrefilter.type !== "all" ? themePrefilter.type : typeFilter;
    const effectiveBackground = useThemePrefilter && themePrefilter.background !== "all" ? themePrefilter.background : backgroundFilter;
    const effectiveExcludeMythic = excludeMythic || (useThemePrefilter && themePrefilter.excludeMythic);
    const effectiveExcludedTypes = useThemePrefilter ? themePrefilter.excludedTypes : [];
    return filterObjectsForDailyContest(objects, query, effectiveType, effectiveBackground, effectiveExcludeMythic, effectiveExcludedTypes);
  }, [backgroundFilter, excludeMythic, objects, query, themePrefilter, typeFilter, useThemePrefilter]);
  const filteredObjects = dailyFilteredObjects.slice(0, 100);

  async function reload(options: ApiRequestOptions = {}) {
    setLoading(true);
    setError("");
    try {
      const response = await api.dailyContestToday(options);
      setContest(response);
    } catch (err) {
      if (!isAbortError(err)) setError(errorText(err));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    const controller = new AbortController();
    void reload({ signal: controller.signal });
    return () => controller.abort();
  }, []);

  async function submit() {
    if (!selectedObject || !contest || contest.my_remaining_submissions <= 0) return;
    setSubmitting(true);
    setError("");
    try {
      const response = await api.submitDailyContest(selectedObject.id);
      setContest(response);
      setLastSubmission(response.submission);
      onToast(response.submission.entered_leaderboard ? `日赛入榜：第 ${response.submission.final_rank} 名` : "日赛评审完成");
    } catch (err) {
      setError(errorText(err));
    } finally {
      setSubmitting(false);
    }
  }

  const submitDisabled = submitting || loading || !selectedObject || !contest || contest.my_remaining_submissions <= 0;

  return (
    <section className="panel-column daily-contest-page">
      <div className="section-heading">
        <h2>日赛</h2>
        <button className="icon-text-button" onClick={() => void reload()} disabled={loading || submitting}>
          <RefreshCcw size={16} className={loading ? "spin-icon" : ""} />
          {loading ? "刷新中" : "刷新"}
        </button>
      </div>
      {error && <p className="form-error">{error}</p>}
      {loading && !contest && <LoadingState label="读取今日主题" />}
      {contest && (
        <>
          <article className="daily-theme-panel">
            <div className="daily-theme-copy">
              <small>{contest.contest.contest_date}</small>
              <h3>{contest.contest.title}</h3>
              <p>{contest.contest.description}</p>
            </div>
            <div className="daily-theme-goal">
              <strong>评判目标</strong>
              <span>{contest.contest.judging_goal}</span>
            </div>
            <div className="daily-constraints">
              {contest.contest.constraints.map((item) => (
                <span key={item}>{item}</span>
              ))}
            </div>
            <div className="daily-attempts">
              <strong>{contest.my_remaining_submissions}</strong>
              <span>剩余提交 / {contest.my_submission_limit}</span>
            </div>
          </article>

          <section className="daily-submit-panel">
            <div className="section-heading">
              <h3>提交对象</h3>
              <span className="muted">
                {selectedObject ? `已选 ${selectedObject.emoji} ${selectedObject.name}` : `显示 ${filteredObjects.length}/${dailyFilteredObjects.length} 个`}
              </span>
            </div>
            <div className="daily-object-search">
              <Search size={16} />
              <input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="搜索已发现对象" aria-label="搜索日赛对象" />
            </div>
            <div className="daily-prefilter-bar">
              <label className="daily-prefilter-toggle">
                <input type="checkbox" checked={useThemePrefilter} onChange={(event) => setUseThemePrefilter(event.target.checked)} />
                主题预筛
              </label>
              <select value={typeFilter} onChange={(event) => setTypeFilter(event.target.value as ObjectType | "all")} disabled={useThemePrefilter && themePrefilter.type !== "all"} aria-label="日赛对象类型筛选">
                {typeFilterTabs.map((item) => (
                  <option key={item.value} value={item.value}>{item.label}</option>
                ))}
              </select>
              <select value={backgroundFilter} onChange={(event) => setBackgroundFilter(event.target.value as ObjectBackgroundFilter)} disabled={useThemePrefilter && themePrefilter.background !== "all"} aria-label="日赛对象背景筛选">
                {dailyBackgroundFilters.map((item) => (
                  <option key={item.value} value={item.value}>{item.label}</option>
                ))}
              </select>
              <label className="daily-prefilter-toggle">
                <input type="checkbox" checked={excludeMythic || (useThemePrefilter && themePrefilter.excludeMythic)} onChange={(event) => setExcludeMythic(event.target.checked)} disabled={useThemePrefilter && themePrefilter.excludeMythic} />
                排除神话
              </label>
              <button className="text-button" onClick={() => {
                setQuery("");
                setTypeFilter("all");
                setBackgroundFilter("all");
                setExcludeMythic(false);
                setUseThemePrefilter(false);
              }}>
                显示全部
              </button>
            </div>
            {useThemePrefilter && (themePrefilter.type !== "all" || themePrefilter.excludedTypes.length || themePrefilter.background !== "all" || themePrefilter.excludeMythic) && (
              <p className="daily-prefilter-note">
                已根据主题优先显示
                {themePrefilter.type !== "all" ? `「${typeLabels[themePrefilter.type]}」` : ""}
                {themePrefilter.excludedTypes.map((type) => `「非${typeLabels[type]}」`).join("")}
                {themePrefilter.background !== "all" ? `「${themePrefilter.background}背景」` : ""}
                {themePrefilter.excludeMythic ? "「非神话」" : ""}
                候选。
              </p>
            )}
            <div className="daily-object-list">
              {!filteredObjects.length && <EmptyState text="没有匹配对象" />}
              {filteredObjects.map((object) => (
                <button
                  key={object.id}
                  className={selectedId === object.id ? "daily-object-option active" : "daily-object-option"}
                  onClick={() => setSelectedId(object.id)}
                >
                  <span>{object.emoji}</span>
                  <strong>{object.name}</strong>
                  <small>{typeLabels[object.type]}</small>
                </button>
              ))}
            </div>
            <button className="primary-button" onClick={() => void submit()} disabled={submitDisabled}>
              <Trophy size={18} />
              {submitting ? "评审中" : contest.my_remaining_submissions <= 0 ? "今日次数已用完" : "提交日赛"}
            </button>
          </section>

          {lastSubmission && (
            <article className="daily-result-panel">
              <h3>{lastSubmission.entered_leaderboard ? `进入第 ${lastSubmission.final_rank} 名` : lastSubmission.eligible ? "未进入前五" : "不符合主题"}</h3>
              <p>{lastSubmission.judge_comment}</p>
              {!!lastSubmission.comparison.length && (
                <div className="daily-comparison-list">
                  {lastSubmission.comparison.map((item) => <span key={item}>{item}</span>)}
                </div>
              )}
            </article>
          )}

          <section className="daily-board">
            <div className="section-heading">
              <h3>今日前五</h3>
            </div>
            {!contest.leaderboard.length && <EmptyState text="还没有入榜对象" />}
            <div className="daily-rank-list">
              {contest.leaderboard.map((entry) => (
                <article key={entry.submission_id} className="daily-rank-row">
                  <strong>#{entry.rank}</strong>
                  <span>{entry.object.emoji}</span>
                  <div>
                    <b>{entry.object.name}</b>
                    <small>{entry.nickname} · {typeLabels[entry.object.type]}</small>
                    <p>{entry.judge_comment}</p>
                  </div>
                </article>
              ))}
            </div>
          </section>

          <section className="daily-submissions">
            <div className="section-heading">
              <h3>我的提交</h3>
            </div>
            {!contest.my_submissions.length && <EmptyState text="今日尚未提交" />}
            <div className="daily-submission-list">
              {contest.my_submissions.map((submission) => (
                <article key={submission.id} className="daily-submission-row">
                  <span>{submission.object.emoji}</span>
                  <div>
                    <strong>{submission.object.name}</strong>
                    <small>
                      {submission.entered_leaderboard
                        ? `第 ${submission.final_rank} 名`
                        : submission.eligible
                          ? "未入前五"
                          : "不符合主题"}
                    </small>
                    <p>{submission.judge_comment}</p>
                  </div>
                </article>
              ))}
            </div>
          </section>
        </>
      )}
    </section>
  );
}

