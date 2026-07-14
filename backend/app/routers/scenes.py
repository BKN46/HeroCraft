from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..db import get_db, release_connection
from ..models import User, utcnow
from ..schemas import (
    BattleSceneOut,
    CustomBattleSceneManageOut,
    CustomBattleSceneMutationResponse,
    CustomBattleSceneRequest,
    SceneLeaderboardEntry,
    SceneLeaderboardResponse,
)
from ..security import get_current_user
from ..services.custom_battle_scenes import (
    CUSTOM_SCENE_ACTIVE,
    archive_custom_scene,
    create_custom_scene,
    custom_scene_manage_payload,
    list_owned_custom_scenes,
    next_edit_at,
    normalize_custom_scene_submission,
    require_owned_custom_scene,
    restore_custom_scene,
    update_custom_scene,
)
from ..services.llm import LLMCustomSceneReviewResult, review_custom_battle_scene
from ..services.scene_leaderboard import (
    cached_scene_leaderboard_entries,
    current_player_scene_entry,
    get_scene_leaderboard_cache,
)
from ..services.scenes import (
    all_scene_payloads,
    custom_scene_database_id,
    custom_scene_external_id,
    require_battle_scene,
    scene_heat_counts,
    scene_payload,
)

router = APIRouter(prefix="/battle-scenes", tags=["battle-scenes"])


@router.get("", response_model=list[BattleSceneOut])
def battle_scenes(
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[BattleSceneOut]:
    return [BattleSceneOut(**item) for item in all_scene_payloads(db)]


@router.get("/mine", response_model=list[CustomBattleSceneManageOut])
def my_battle_scenes(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[CustomBattleSceneManageOut]:
    return [CustomBattleSceneManageOut(**item) for item in list_owned_custom_scenes(db, user)]


@router.post("/custom", response_model=CustomBattleSceneMutationResponse)
async def create_player_battle_scene(
    payload: CustomBattleSceneRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CustomBattleSceneMutationResponse:
    icon, title, description = normalize_custom_scene_submission(payload.icon, payload.title, payload.description)
    user_id = user.id
    release_connection(db, commit=True)
    try:
        timed = await review_custom_battle_scene(
            icon,
            title,
            description,
            user_id=user_id,
            source="player",
            context={"action": "create"},
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail="自定义场景审核暂时失败，请稍后重试") from exc
    assert isinstance(timed.data, LLMCustomSceneReviewResult)
    if not timed.data.approved:
        raise HTTPException(status_code=400, detail=timed.data.reason)
    fresh_user = db.get(User, user_id)
    if fresh_user is None:
        raise HTTPException(status_code=404, detail="玩家不存在")
    scene = create_custom_scene(
        db,
        fresh_user,
        icon=icon,
        title=title,
        description=description,
        review=timed.data,
        raw_response=timed.raw,
    )
    manage = custom_scene_manage_payload(scene, fresh_user.nickname, heat=0)
    return CustomBattleSceneMutationResponse(scene=CustomBattleSceneManageOut(**manage), diamonds=fresh_user.diamonds)


@router.patch("/custom/{scene_id}", response_model=CustomBattleSceneMutationResponse)
async def update_player_battle_scene(
    scene_id: str,
    payload: CustomBattleSceneRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CustomBattleSceneMutationResponse:
    database_id = custom_scene_database_id(scene_id)
    if database_id is None:
        raise HTTPException(status_code=404, detail="自定义场景不存在")
    scene = require_owned_custom_scene(db, user, database_id)
    if scene.status != CUSTOM_SCENE_ACTIVE:
        raise HTTPException(status_code=409, detail="只有公开中的场景可以修改")
    if utcnow() < next_edit_at(scene):
        raise HTTPException(status_code=429, detail=f"每 7 天只能修改一次，下次可修改时间为 {next_edit_at(scene).isoformat()}")
    icon, title, description = normalize_custom_scene_submission(payload.icon, payload.title, payload.description)
    user_id = user.id
    release_connection(db, commit=True)
    try:
        timed = await review_custom_battle_scene(
            icon,
            title,
            description,
            user_id=user_id,
            source="player",
            context={"action": "update", "scene_id": scene_id},
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail="自定义场景审核暂时失败，请稍后重试") from exc
    assert isinstance(timed.data, LLMCustomSceneReviewResult)
    if not timed.data.approved:
        raise HTTPException(status_code=400, detail=timed.data.reason)
    fresh_user = db.get(User, user_id)
    if fresh_user is None:
        raise HTTPException(status_code=404, detail="玩家不存在")
    fresh_scene = require_owned_custom_scene(db, fresh_user, database_id)
    updated = update_custom_scene(
        db,
        fresh_user,
        fresh_scene,
        icon=icon,
        title=title,
        description=description,
        review=timed.data,
        raw_response=timed.raw,
    )
    heat = scene_heat_counts(db).get(scene_id, 0)
    return CustomBattleSceneMutationResponse(
        scene=CustomBattleSceneManageOut(**custom_scene_manage_payload(updated, fresh_user.nickname, heat=heat)),
        diamonds=fresh_user.diamonds,
    )


def _owned_scene_mutation_response(db: Session, user: User, scene, *, action: str) -> CustomBattleSceneMutationResponse:
    updated = archive_custom_scene(db, user, scene) if action == "archive" else restore_custom_scene(db, user, scene)
    heat = scene_heat_counts(db).get(custom_scene_external_id(updated.id), 0)
    return CustomBattleSceneMutationResponse(
        scene=CustomBattleSceneManageOut(**custom_scene_manage_payload(updated, user.nickname, heat=heat)),
        diamonds=user.diamonds,
    )


@router.post("/custom/{scene_id}/archive", response_model=CustomBattleSceneMutationResponse)
def archive_player_battle_scene(
    scene_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CustomBattleSceneMutationResponse:
    database_id = custom_scene_database_id(scene_id)
    if database_id is None:
        raise HTTPException(status_code=404, detail="自定义场景不存在")
    return _owned_scene_mutation_response(db, user, require_owned_custom_scene(db, user, database_id), action="archive")


@router.post("/custom/{scene_id}/restore", response_model=CustomBattleSceneMutationResponse)
def restore_player_battle_scene(
    scene_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CustomBattleSceneMutationResponse:
    database_id = custom_scene_database_id(scene_id)
    if database_id is None:
        raise HTTPException(status_code=404, detail="自定义场景不存在")
    return _owned_scene_mutation_response(db, user, require_owned_custom_scene(db, user, database_id), action="restore")


@router.get("/{scene_id}/leaderboard", response_model=SceneLeaderboardResponse)
def scene_leaderboard(
    scene_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SceneLeaderboardResponse:
    scene = require_battle_scene(scene_id, db)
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
