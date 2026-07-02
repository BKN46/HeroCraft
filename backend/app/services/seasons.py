from __future__ import annotations

import json
from datetime import datetime, timezone

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from ..models import Battle, LeaderboardCache, Season, SeasonStanding, User, utcnow
from .battle import ELO_FIELDS, RANKED_BACKGROUNDS, get_ranked_elo, reset_user_elo


LEADERBOARD_TTL_SECONDS = 600


def month_key(moment: datetime | None = None) -> str:
    current = moment or datetime.now(timezone.utc)
    return f"{current.year:04d}-{current.month:02d}"


def month_bounds(month: str) -> tuple[datetime, datetime]:
    year, month_num = [int(part) for part in month.split("-", 1)]
    starts_at = datetime(year, month_num, 1, tzinfo=timezone.utc)
    if month_num == 12:
        ends_at = datetime(year + 1, 1, 1, tzinfo=timezone.utc)
    else:
        ends_at = datetime(year, month_num + 1, 1, tzinfo=timezone.utc)
    return starts_at, ends_at


def _utc(moment: datetime) -> datetime:
    if moment.tzinfo is None:
        return moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def ensure_current_season(db: Session) -> Season:
    current_month = month_key()
    current = db.scalar(select(Season).where(Season.month == current_month))
    archived_any = archive_previous_active_seasons(db, current_month)
    if current is None:
        starts_at, ends_at = month_bounds(current_month)
        current = Season(month=current_month, starts_at=starts_at, ends_at=ends_at, status="active")
        db.add(current)
        db.flush()
    if current.status != "active":
        current.status = "active"
        current.archived_at = None
    if archived_any:
        reset_all_elo(db)
        clear_leaderboard_cache(db)
    return current


def archive_previous_active_seasons(db: Session, current_month: str) -> bool:
    old_seasons = db.scalars(
        select(Season).where(Season.status == "active", Season.month != current_month).order_by(Season.month)
    ).all()
    archived_any = False
    for season in old_seasons:
        archive_season(db, season)
        archived_any = True
    return archived_any


def archive_season(db: Session, season: Season) -> None:
    if season.status == "archived":
        return
    for mode in ("solo", "team"):
        for background_pool in RANKED_BACKGROUNDS:
            elo_col = _elo_column(mode, background_pool)
            users = db.scalars(select(User).order_by(elo_col.desc(), User.id.asc())).all()
            rank = 1
            for user in users:
                wins, losses = _battle_counts(db, user, mode, season, background_pool)
                if wins + losses == 0:
                    continue
                final_elo = get_ranked_elo(user, mode, background_pool) or 1000
                existing = db.scalar(
                    select(SeasonStanding).where(
                        SeasonStanding.season_id == season.id,
                        SeasonStanding.user_id == user.id,
                        SeasonStanding.mode == mode,
                        SeasonStanding.background_pool == background_pool,
                    )
                )
                if existing:
                    existing.final_elo = final_elo
                    existing.rank = rank
                else:
                    db.add(
                        SeasonStanding(
                            season_id=season.id,
                            user_id=user.id,
                            mode=mode,
                            background_pool=background_pool,
                            final_elo=final_elo,
                            rank=rank,
                        )
                    )
                rank += 1
    season.status = "archived"
    season.archived_at = utcnow()
    db.flush()


def reset_all_elo(db: Session) -> None:
    for user in db.scalars(select(User)).all():
        reset_user_elo(user)


def clear_leaderboard_cache(db: Session) -> None:
    for cache in db.scalars(select(LeaderboardCache)).all():
        db.delete(cache)
    db.flush()


def _elo_column(mode: str, background_pool: str):
    field = ELO_FIELDS[(mode, background_pool)]
    return getattr(User, field)


def _battle_counts(db: Session, user: User, mode: str, season: Season, background_pool: str) -> tuple[int, int]:
    base = and_(
        Battle.mode == mode,
        Battle.battle_type == "ranked",
        Battle.background_pool == background_pool,
        Battle.created_at >= season.starts_at,
        Battle.created_at < season.ends_at,
        or_(Battle.attacker_id == user.id, Battle.defender_id == user.id),
    )
    wins = db.scalar(select(func.count(Battle.id)).where(base, Battle.winner_user_id == user.id)) or 0
    losses = (
        db.scalar(select(func.count(Battle.id)).where(base, Battle.winner_user_id != user.id))
        or 0
    )
    return wins, losses


def build_leaderboard_entries(db: Session, mode: str, background_pool: str, season: Season, limit: int = 100) -> list[dict]:
    elo_col = _elo_column(mode, background_pool)
    users = db.scalars(select(User).order_by(elo_col.desc(), User.id.asc())).all()
    entries: list[dict] = []
    for user in users:
        wins, losses = _battle_counts(db, user, mode, season, background_pool)
        if wins + losses == 0:
            continue
        entries.append(
            {
                "rank": len(entries) + 1,
                "user_id": user.id,
                "nickname": user.nickname,
                "elo": get_ranked_elo(user, mode, background_pool) or 1000,
                "wins": wins,
                "losses": losses,
            }
        )
        if len(entries) >= limit:
            break
    return entries


def refresh_leaderboard(db: Session, mode: str, background_pool: str) -> LeaderboardCache:
    season = ensure_current_season(db)
    entries = build_leaderboard_entries(db, mode, background_pool, season)
    cache = db.scalar(
        select(LeaderboardCache).where(
            LeaderboardCache.season_id == season.id,
            LeaderboardCache.mode == mode,
            LeaderboardCache.background_pool == background_pool,
        )
    )
    if cache is None:
        cache = LeaderboardCache(season_id=season.id, mode=mode, background_pool=background_pool, entries_json="[]")
        db.add(cache)
    cache.entries_json = json.dumps(entries, ensure_ascii=False)
    cache.generated_at = utcnow()
    db.flush()
    return cache


def get_leaderboard_cache(db: Session, mode: str, background_pool: str) -> tuple[Season, LeaderboardCache]:
    season = ensure_current_season(db)
    cache = db.scalar(
        select(LeaderboardCache).where(
            LeaderboardCache.season_id == season.id,
            LeaderboardCache.mode == mode,
            LeaderboardCache.background_pool == background_pool,
        )
    )
    now = utcnow()
    contains_unranked_players = False
    if cache is not None:
        try:
            contains_unranked_players = any((entry.get("wins", 0) + entry.get("losses", 0)) == 0 for entry in json.loads(cache.entries_json))
        except (TypeError, ValueError, json.JSONDecodeError):
            contains_unranked_players = True
    if (
        cache is None
        or contains_unranked_players
        or (now - _utc(cache.generated_at)).total_seconds() >= LEADERBOARD_TTL_SECONDS
    ):
        cache = refresh_leaderboard(db, mode, background_pool)
    return season, cache


def current_player_entry(db: Session, user: User, mode: str, background_pool: str, season: Season) -> dict | None:
    elo_col = _elo_column(mode, background_pool)
    users = db.scalars(select(User).order_by(elo_col.desc(), User.id.asc())).all()
    rank = 1
    for candidate in users:
        wins, losses = _battle_counts(db, candidate, mode, season, background_pool)
        if wins + losses == 0:
            continue
        if candidate.id == user.id:
            return {
                "rank": rank,
                "user_id": candidate.id,
                "nickname": candidate.nickname,
                "elo": get_ranked_elo(candidate, mode, background_pool) or 1000,
                "wins": wins,
                "losses": losses,
            }
        rank += 1
    return None
