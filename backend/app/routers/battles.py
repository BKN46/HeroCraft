from __future__ import annotations

import json

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Battle, BattleImageGeneration, User
from ..schemas import (
    BattleImageGenerationOut,
    BattleImageGenerationRequest,
    BattleImageGenerationResponse,
    BattleSceneOut,
    BattleOut,
    BattleStartRequest,
    FriendChallengeRequest,
)
from ..security import get_current_user
from ..services.battle import are_friends, run_battle_transaction
from ..services.battle_images import (
    battle_image_file_path,
    battle_image_generation_map,
    battle_image_generation_payload,
    get_battle_image_generation,
    require_battle_participant,
    run_battle_image_generation,
    start_battle_image_generation,
)
from ..services.scenes import get_battle_scene, scene_payload

router = APIRouter(tags=["battles"])

TROPHY_REASONS = {
    "not_applicable": None,
    "granted": None,
    "no_candidate": "对手没有你未拥有的对象，未获得战利品",
}


def battle_trophy_payload(battle: Battle) -> dict:
    status = battle.trophy_status or "not_applicable"
    if status not in TROPHY_REASONS:
        status = "not_applicable"
    obj = None
    if battle.trophy_snapshot:
        try:
            obj = json.loads(battle.trophy_snapshot)
        except json.JSONDecodeError:
            obj = None
    return {
        "status": status,
        "object": obj,
        "reason": TROPHY_REASONS.get(status),
    }


def battle_participant_nicknames(db: Session, battles: list[Battle]) -> dict[int, str]:
    user_ids = {item.attacker_id for item in battles} | {item.defender_id for item in battles}
    if not user_ids:
        return {}
    rows = db.execute(select(User.id, User.nickname).where(User.id.in_(user_ids))).all()
    return {int(user_id): nickname for user_id, nickname in rows}


def battle_out(
    db: Session,
    battle: Battle,
    participant_nicknames: dict[int, str] | None = None,
    *,
    image_generation: BattleImageGeneration | None = None,
) -> BattleOut:
    if participant_nicknames is None:
        participant_nicknames = battle_participant_nicknames(db, [battle])
    scene_snapshot = None
    if battle.scene_snapshot_json:
        try:
            parsed_scene = json.loads(battle.scene_snapshot_json)
            if isinstance(parsed_scene, dict):
                scene_snapshot = parsed_scene
        except (TypeError, ValueError, json.JSONDecodeError):
            scene_snapshot = None
    scene = get_battle_scene(getattr(battle, "scene_id", None), db)
    return BattleOut(
        id=battle.id,
        mode=battle.mode,  # type: ignore[arg-type]
        battle_type=battle.battle_type,  # type: ignore[arg-type]
        scene_id=getattr(battle, "scene_id", "casual") or "casual",
        scene=BattleSceneOut(**scene_snapshot) if scene_snapshot else (BattleSceneOut(**scene_payload(scene)) if scene else None),
        background_pool=battle.background_pool,  # type: ignore[arg-type]
        attacker_id=battle.attacker_id,
        attacker_nickname=participant_nicknames.get(battle.attacker_id, f"玩家#{battle.attacker_id}"),
        defender_id=battle.defender_id,
        defender_nickname=participant_nicknames.get(battle.defender_id, f"玩家#{battle.defender_id}"),
        winner_user_id=battle.winner_user_id,
        environment=battle.environment,
        weather=battle.weather,
        summary=battle.summary,
        attacker_elo_before=battle.attacker_elo_before,
        attacker_elo_after=battle.attacker_elo_after,
        defender_elo_before=battle.defender_elo_before,
        defender_elo_after=battle.defender_elo_after,
        llm_raw_response=battle.llm_raw_response,
        llm_latency_ms=battle.llm_latency_ms,
        payment_method=getattr(battle, "payment_method", "chance") or "chance",
        diamond_cost=int(getattr(battle, "diamond_cost", 0) or 0),
        llm_total_tokens=int(getattr(battle, "llm_total_tokens", 0) or 0),
        attacker_snapshot=json.loads(battle.attacker_snapshot),
        defender_snapshot=json.loads(battle.defender_snapshot),
        trophy=battle_trophy_payload(battle),
        wish_points_awarded=int(getattr(battle, "wish_points_awarded", 0) or 0),
        image_generation=(
            BattleImageGenerationOut(**battle_image_generation_payload(image_generation))
            if image_generation is not None
            else None
        ),
        created_at=battle.created_at,
    )


@router.post("/battles/match", response_model=BattleOut)
async def start_match(
    payload: BattleStartRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BattleOut:
    if payload.battle_type and payload.battle_type != "casual":
        raise HTTPException(status_code=400, detail="竞技模式已下线，请选择场景直接匹配")
    battle = await run_battle_transaction(db, user, payload.mode, payload.scene_id, "casual")
    return battle_out(db, battle)


@router.post("/battles/friend", response_model=BattleOut)
async def friend_challenge(
    payload: FriendChallengeRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BattleOut:
    friend = db.get(User, payload.friend_id)
    if not friend or not are_friends(db, user.id, friend.id):
        raise HTTPException(status_code=404, detail="好友不存在")
    battle = await run_battle_transaction(
        db,
        user,
        payload.mode,
        payload.scene_id,
        "friend",
        defender=friend,
        payment_method=payload.payment_method,
    )
    return battle_out(db, battle)


@router.get("/battles/mine", response_model=list[BattleOut])
def my_battles(
    limit: int = Query(default=50, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[BattleOut]:
    battles = db.scalars(
        select(Battle)
        .where(or_(Battle.attacker_id == user.id, Battle.defender_id == user.id))
        .order_by(Battle.id.desc())
        .limit(limit)
    ).all()
    participant_nicknames = battle_participant_nicknames(db, list(battles))
    image_generations = battle_image_generation_map(db, [int(item.id) for item in battles], user.id)
    return [
        battle_out(
            db,
            item,
            participant_nicknames,
            image_generation=image_generations.get(int(item.id)),
        )
        for item in battles
    ]


@router.post(
    "/battles/{battle_id}/image-generation",
    response_model=BattleImageGenerationResponse,
    status_code=202,
)
async def create_battle_image_generation(
    battle_id: int,
    payload: BattleImageGenerationRequest,
    background_tasks: BackgroundTasks,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BattleImageGenerationResponse:
    battle = require_battle_participant(db.get(Battle, battle_id), user.id)
    generation, diamonds, scheduled = start_battle_image_generation(
        db,
        battle,
        user,
        payload.request_token,
        payload.style_prompt,
    )
    if scheduled:
        background_tasks.add_task(run_battle_image_generation, generation.id, payload.request_token)
    image_payload = battle_image_generation_payload(generation)
    assert image_payload is not None
    return BattleImageGenerationResponse(
        image_generation=BattleImageGenerationOut(**image_payload),
        diamonds=diamonds,
    )


@router.get(
    "/battles/{battle_id}/image-generation",
    response_model=BattleImageGenerationResponse,
)
def battle_image_generation_status(
    battle_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BattleImageGenerationResponse:
    require_battle_participant(db.get(Battle, battle_id), user.id)
    generation = get_battle_image_generation(db, battle_id, user.id)
    if generation is None:
        raise HTTPException(status_code=404, detail="这条战斗记录还没有生成图片")
    image_payload = battle_image_generation_payload(generation)
    assert image_payload is not None
    return BattleImageGenerationResponse(
        image_generation=BattleImageGenerationOut(**image_payload),
        diamonds=int(user.diamonds),
    )


@router.get("/battle-images/{image_token}.webp", response_class=FileResponse)
def battle_image_file(
    image_token: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> FileResponse:
    generation = db.scalar(
        select(BattleImageGeneration).where(
            BattleImageGeneration.image_token == image_token,
            BattleImageGeneration.user_id == user.id,
        )
    )
    if generation is None:
        raise HTTPException(status_code=404, detail="战斗图片不存在")
    require_battle_participant(db.get(Battle, generation.battle_id), user.id)
    try:
        path = battle_image_file_path(image_token)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="战斗图片不存在") from exc
    if not path.is_file():
        raise HTTPException(status_code=404, detail="战斗图片文件不存在")
    return FileResponse(
        path,
        media_type="image/webp",
        filename=f"herocraft-battle-{generation.battle_id}.webp",
        content_disposition_type="inline",
        headers={"Cache-Control": "private, max-age=31536000, immutable"},
    )


@router.get("/battles/{battle_id}", response_model=BattleOut)
def battle_detail(
    battle_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BattleOut:
    battle = db.get(Battle, battle_id)
    if not battle or (battle.attacker_id != user.id and battle.defender_id != user.id):
        raise HTTPException(status_code=404, detail="战斗不存在")
    return battle_out(
        db,
        battle,
        image_generation=get_battle_image_generation(db, battle.id, user.id),
    )
