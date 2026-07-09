from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import GameObject, PlayerDiscovery, User
from ..schemas import (
    SpeedrunBootstrapResponse,
    SpeedrunCraftRequest,
    SpeedrunCraftResponse,
    SpeedrunLeaderboardResponse,
    SpeedrunMainChallengeOut,
    SpeedrunRecordOut,
    SpeedrunStepOut,
    SpeedrunSubmitRequest,
    SpeedrunSubmitResponse,
)
from ..security import get_current_user
from ..services.speedruns import (
    SPEEDRUN_MAX_STEPS,
    craft_speedrun_step,
    initial_speedrun_objects,
    leaderboard_for_object,
    main_challenge_object,
    speedrun_record_by_id,
    speedrun_record_payload,
    submit_speedrun,
)
from .objects import object_category_ids, object_out

router = APIRouter(prefix="/speedruns", tags=["speedruns"])


def _object_out_for_user(db: Session, user: User, obj: GameObject):
    discovery = db.execute(
        select(PlayerDiscovery.discovered_at, PlayerDiscovery.method).where(
            PlayerDiscovery.user_id == user.id,
            PlayerDiscovery.object_id == obj.id,
        )
    ).one_or_none()
    return object_out(
        obj,
        discovered_at=discovery[0] if discovery else None,
        discovery_method=discovery[1] if discovery else None,
        viewer_user_id=user.id,
        category_ids=object_category_ids(db, user.id, obj.id),
    )


def _leaderboard_response(db: Session, user: User, object_id: int, limit: int = 10) -> SpeedrunLeaderboardResponse:
    payload = leaderboard_for_object(db, user, object_id, limit)
    return SpeedrunLeaderboardResponse(
        object=_object_out_for_user(db, user, payload["object"]),
        entries=payload["entries"],
        current_player=payload["current_player"],
        total_challenge_count=payload["total_challenge_count"],
        challenger_count=payload["challenger_count"],
    )


def _main_challenge_leaderboard_response(db: Session, user: User, limit: int = 10) -> SpeedrunLeaderboardResponse:
    object_id, obj, detail = main_challenge_object(db)
    if object_id is None or obj is None:
        raise HTTPException(status_code=404, detail=detail or "主挑战对象不可用")
    return _leaderboard_response(db, user, object_id, limit)


def _main_challenge_out(db: Session, user: User) -> SpeedrunMainChallengeOut:
    object_id, obj, detail = main_challenge_object(db)
    return SpeedrunMainChallengeOut(
        object_id=object_id,
        object=_object_out_for_user(db, user, obj) if obj is not None else None,
        detail=detail,
    )


@router.get("/bootstrap", response_model=SpeedrunBootstrapResponse)
def bootstrap_speedrun(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SpeedrunBootstrapResponse:
    initial_objects = initial_speedrun_objects(db, user)
    main_challenge = _main_challenge_out(db, user)
    leaderboard = (
        _leaderboard_response(db, user, main_challenge.object_id)
        if main_challenge.object_id is not None and main_challenge.object is not None
        else None
    )
    return SpeedrunBootstrapResponse(
        max_steps=SPEEDRUN_MAX_STEPS,
        initial_objects=[_object_out_for_user(db, user, obj) for obj in initial_objects],
        main_challenge=main_challenge,
        leaderboard=leaderboard,
    )


@router.post("/craft", response_model=SpeedrunCraftResponse)
async def craft_speedrun(
    payload: SpeedrunCraftRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SpeedrunCraftResponse:
    try:
        result = await craft_speedrun_step(
            db,
            user,
            step_index=payload.step_index,
            inventory_object_ids=payload.inventory_object_ids,
            previous_step_token=payload.previous_step_token,
            ingredient_ids=payload.ingredient_ids,
            operation=payload.operation,
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
    result_object = result["result"]
    step_token = result["step_token"]
    inventory_object_ids = result["inventory_object_ids"]
    step = SpeedrunStepOut(
        step_index=result["step_index"],
        operation=payload.operation,
        ingredient_a=_object_out_for_user(db, user, result["ingredient_a"]),
        ingredient_b=_object_out_for_user(db, user, result["ingredient_b"]),
        success=result["success"],
        result=_object_out_for_user(db, user, result_object) if result_object else None,
        failure_reason=result["failure_reason"],
        cached=result["cached"],
        new_discovery=result["new_discovery"],
        first_discovery=result["first_discovery"],
        step_token=step_token,
        inventory_object_ids=inventory_object_ids,
    )
    return SpeedrunCraftResponse(
        success=result["success"],
        result=_object_out_for_user(db, user, result_object) if result_object else None,
        failure_reason=result["failure_reason"],
        cached=result["cached"],
        new_discovery=result["new_discovery"],
        first_discovery=result["first_discovery"],
        plaza_craft_remaining_today=None,
        step=step,
        step_token=step_token,
        inventory_object_ids=inventory_object_ids,
    )


@router.post("/submit", response_model=SpeedrunSubmitResponse)
def submit_speedrun_result(
    payload: SpeedrunSubmitRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SpeedrunSubmitResponse:
    try:
        record, improved = submit_speedrun(
            db,
            user,
            result_object_id=payload.result_object_id,
            tokens=[item.token for item in payload.steps],
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
    db.refresh(record)
    return SpeedrunSubmitResponse(
        record=SpeedrunRecordOut(**speedrun_record_payload(record)),
        improved=improved,
        leaderboard=_leaderboard_response(db, user, payload.result_object_id),
    )


@router.get("/leaderboard", response_model=SpeedrunLeaderboardResponse)
def speedrun_leaderboard(
    object_id: int | None = Query(default=None, include_in_schema=False),
    limit: int = Query(default=10, ge=1, le=50),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SpeedrunLeaderboardResponse:
    if object_id is not None:
        raise HTTPException(status_code=400, detail="竞速榜不支持对象 ID 查询")
    return _main_challenge_leaderboard_response(db, user, limit)


@router.get("/records/{record_id}", response_model=SpeedrunRecordOut)
def speedrun_record_detail(
    record_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SpeedrunRecordOut:
    record = speedrun_record_by_id(db, user, record_id)
    return SpeedrunRecordOut(**speedrun_record_payload(record))
