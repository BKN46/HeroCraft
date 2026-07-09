from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import User
from ..schemas import BattleSceneOut, SceneLeaderboardEntry, SceneLeaderboardResponse
from ..security import get_current_user
from ..services.scene_leaderboard import (
    cached_scene_leaderboard_entries,
    current_player_scene_entry,
    get_scene_leaderboard_cache,
)
from ..services.scenes import all_scene_payloads, require_battle_scene, scene_payload

router = APIRouter(prefix="/battle-scenes", tags=["battle-scenes"])


@router.get("", response_model=list[BattleSceneOut])
def battle_scenes() -> list[BattleSceneOut]:
    return [BattleSceneOut(**item) for item in all_scene_payloads()]


@router.get("/{scene_id}/leaderboard", response_model=SceneLeaderboardResponse)
def scene_leaderboard(
    scene_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SceneLeaderboardResponse:
    scene = require_battle_scene(scene_id)
    cache = get_scene_leaderboard_cache(db, scene.id)
    entries = [SceneLeaderboardEntry(**entry) for entry in cached_scene_leaderboard_entries(cache)]
    current = current_player_scene_entry(db, scene.id, user)
    db.commit()
    return SceneLeaderboardResponse(
        scene=BattleSceneOut(**scene_payload(scene)),
        generated_at=cache.generated_at,
        entries=entries,
        current_player=SceneLeaderboardEntry(**current) if current else None,
    )
