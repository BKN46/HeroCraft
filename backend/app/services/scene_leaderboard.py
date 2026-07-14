from __future__ import annotations

import json

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import Battle, SceneLeaderboardCache, User, utcnow
from .scenes import all_battle_scenes, get_battle_scene


SCENE_LEADERBOARD_LIMIT = 10


def _scene_win_filter(scene_id: str, ranking_started_at=None):
    filters = [
        Battle.scene_id == scene_id,
        Battle.scene_snapshot_json.is_not(None),
        Battle.battle_type == "casual",
        Battle.winner_user_id.is_not(None),
    ]
    if ranking_started_at is not None:
        filters.append(Battle.created_at >= ranking_started_at)
    return tuple(filters)


def build_scene_leaderboard_entries(db: Session, scene_id: str, limit: int = SCENE_LEADERBOARD_LIMIT) -> list[dict]:
    scene = get_battle_scene(scene_id, db)
    if scene is None:
        return []
    rows = db.execute(
        select(User.id, User.nickname, func.count(Battle.id).label("wins"))
        .join(Battle, Battle.winner_user_id == User.id)
        .where(*_scene_win_filter(scene_id, scene.ranking_started_at if scene.source == "custom" else None))
        .group_by(User.id, User.nickname)
        .order_by(func.count(Battle.id).desc(), User.id.asc())
        .limit(limit)
    ).all()
    return [
        {
            "rank": index,
            "user_id": int(user_id),
            "nickname": nickname,
            "wins": int(wins),
        }
        for index, (user_id, nickname, wins) in enumerate(rows, start=1)
    ]


def refresh_scene_leaderboard(db: Session, scene_id: str) -> SceneLeaderboardCache:
    cache = db.scalar(select(SceneLeaderboardCache).where(SceneLeaderboardCache.scene_id == scene_id))
    if cache is None:
        cache = SceneLeaderboardCache(scene_id=scene_id, entries_json="[]")
        db.add(cache)
    cache.entries_json = json.dumps(build_scene_leaderboard_entries(db, scene_id), ensure_ascii=False)
    cache.generated_at = utcnow()
    db.flush()
    return cache


def refresh_all_scene_leaderboards(db: Session) -> list[SceneLeaderboardCache]:
    return [refresh_scene_leaderboard(db, scene.id) for scene in all_battle_scenes(db)]


def get_scene_leaderboard_cache(db: Session, scene_id: str) -> SceneLeaderboardCache:
    cache = db.scalar(select(SceneLeaderboardCache).where(SceneLeaderboardCache.scene_id == scene_id))
    if cache is None:
        cache = SceneLeaderboardCache(scene_id=scene_id, entries_json="[]")
        db.add(cache)
        db.flush()
    return cache


def cached_scene_leaderboard_entries(cache: SceneLeaderboardCache) -> list[dict]:
    try:
        entries = json.loads(cache.entries_json)
    except (TypeError, ValueError, json.JSONDecodeError):
        return []
    if not isinstance(entries, list):
        return []
    return [entry for entry in entries if isinstance(entry, dict)]


def current_player_scene_entry(db: Session, scene_id: str, user: User) -> dict | None:
    scene = get_battle_scene(scene_id, db)
    if scene is None:
        return None
    filters = _scene_win_filter(scene_id, scene.ranking_started_at if scene.source == "custom" else None)
    wins = (
        db.scalar(
            select(func.count(Battle.id)).where(
                *filters,
                Battle.winner_user_id == user.id,
            )
        )
        or 0
    )
    wins = int(wins)
    if wins <= 0:
        return None
    ahead_rows = db.execute(
        select(Battle.winner_user_id, func.count(Battle.id).label("wins"))
        .where(*filters)
        .group_by(Battle.winner_user_id)
        .having(
            (func.count(Battle.id) > wins)
            | ((func.count(Battle.id) == wins) & (Battle.winner_user_id < user.id))
        )
    ).all()
    return {
        "rank": len(ahead_rows) + 1,
        "user_id": int(user.id),
        "nickname": user.nickname,
        "wins": wins,
    }
