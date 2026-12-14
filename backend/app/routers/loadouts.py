from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db, release_connection
from ..models import Loadout, User, utcnow
from ..schemas import BattleMode, LoadoutDeleteResponse, LoadoutOut, LoadoutSaveRequest
from ..security import get_current_user
from ..services.battle import loadout_data_to_snapshot, loadout_review_snapshot, validate_loadout_data
from ..services.equipment_enrichment import apply_equipment_enrichment_result, load_equipment_for_enrichment
from ..services.llm import (
    LLMLoadoutReviewResult,
    LLMEquipmentEnrichmentResult,
    generate_equipment_enrichment,
    llm_failure_public_message,
    review_loadout_for_scene,
)
from ..services.scenes import BATTLE_SCENES, CASUAL_SCENE_ID, require_battle_scene, scene_review_payload

router = APIRouter(prefix="/loadouts", tags=["loadouts"])


def loadout_out(loadout: Loadout | None, mode: BattleMode) -> LoadoutOut:
    data = json.loads(loadout.data_json) if loadout else {"members": []}
    return LoadoutOut(
        mode=mode,
        scene_id=loadout.scene_id if loadout else CASUAL_SCENE_ID,
        members=data["members"],
        review_status=loadout.review_status if loadout else "not_required",
        review_reason=loadout.review_reason if loadout else None,
        updated_at=loadout.updated_at if loadout else None,
    )


def empty_loadout_out(mode: BattleMode, scene_id: str) -> LoadoutOut:
    return LoadoutOut(mode=mode, scene_id=scene_id, members=[])  # type: ignore[arg-type]


@router.get("", response_model=list[LoadoutOut])
def get_loadouts(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[LoadoutOut]:
    rows = {
        (item.scene_id, item.mode): item
        for item in db.scalars(select(Loadout).where(Loadout.user_id == user.id)).all()
    }
    result = []
    for scene in BATTLE_SCENES:
        for mode in ("solo", "team"):
            loadout = rows.get((scene.id, mode))
            result.append(loadout_out(loadout, mode) if loadout else empty_loadout_out(mode, scene.id))  # type: ignore[arg-type]
    official_scene_ids = {scene.id for scene in BATTLE_SCENES}
    result.extend(
        loadout_out(loadout, loadout.mode)  # type: ignore[arg-type]
        for (scene_id, _mode), loadout in rows.items()
        if scene_id not in official_scene_ids
    )
    return result


@router.delete("/{mode}/{scene_id}", response_model=LoadoutDeleteResponse)
def delete_loadout(
    mode: BattleMode,
    scene_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> LoadoutDeleteResponse:
    loadout = db.scalar(
        select(Loadout).where(
            Loadout.user_id == user.id,
            Loadout.mode == mode,
            Loadout.scene_id == scene_id,
        )
    )
    deleted = loadout is not None
    if loadout is not None:
        db.delete(loadout)
    db.commit()
    return LoadoutDeleteResponse(mode=mode, scene_id=scene_id, deleted=deleted)


@router.put("/{mode}", response_model=LoadoutOut)
async def save_loadout(
    mode: BattleMode,
    payload: LoadoutSaveRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> LoadoutOut:
    scene = require_battle_scene(payload.scene_id, db)
    members = [member.model_dump() for member in payload.members]
    validate_loadout_data(db, user, mode, members)
    review_status = "not_required"
    review_reason = "休闲模式不需要场景审核"
    review_raw_response = None
    reviewed_at = None
    if scene.kind == "strict":
        equipment_ids = sorted(
            {
                int(equipment_id)
                for member in members
                for equipment_id in member.get("equipment_ids", [])
                if int(equipment_id) > 0
            }
        )
        equipment = load_equipment_for_enrichment(db, object_ids=equipment_ids)
        if equipment:
            enrichment_ids = [int(item.id) for item in equipment]
            release_connection(db, commit=True)
            try:
                timed = await generate_equipment_enrichment(
                    equipment,
                    user_id=user.id,
                    source="player",
                    context={
                        "trigger": "loadout_scene_review",
                        "scene_id": scene.id,
                        "mode": mode,
                        "equipment_ids": enrichment_ids,
                    },
                )
            except RuntimeError as exc:
                raise HTTPException(
                    status_code=502,
                    detail=llm_failure_public_message(exc, "装备词条补齐暂时失败，请稍后重试"),
                ) from exc
            assert isinstance(timed.data, LLMEquipmentEnrichmentResult)
            fresh_equipment = load_equipment_for_enrichment(db, object_ids=enrichment_ids, only_missing=False)
            apply_equipment_enrichment_result(
                db,
                fresh_equipment,
                timed.data,
                source="loadout_scene_review",
                raw_response=timed.raw,
            )
            db.commit()
        snapshot = loadout_review_snapshot(loadout_data_to_snapshot(db, mode, members, scene.battle_background, scene))
        release_connection(db, commit=True)
        try:
            timed_review = await review_loadout_for_scene(
                scene_review_payload(scene),
                snapshot,
                user_id=user.id,
                source="player",
                context={"scene_id": scene.id, "mode": mode},
            )
        except RuntimeError as exc:
            raise HTTPException(
                status_code=502,
                detail=llm_failure_public_message(exc, "阵容场景审核暂时失败，请稍后重试"),
            ) from exc
        assert isinstance(timed_review.data, LLMLoadoutReviewResult)
        review_raw_response = timed_review.raw
        review_reason = timed_review.data.reason
        if not timed_review.data.approved:
            raise HTTPException(status_code=400, detail=review_reason)
        review_status = "approved"
        reviewed_at = utcnow()
    loadout = db.scalar(
        select(Loadout).where(Loadout.user_id == user.id, Loadout.mode == mode, Loadout.scene_id == scene.id)
    )
    if not loadout:
        loadout = Loadout(user_id=user.id, scene_id=scene.id, mode=mode, data_json="")
        db.add(loadout)
    loadout.data_json = json.dumps({"members": members}, ensure_ascii=False)
    loadout.review_status = review_status
    loadout.review_reason = review_reason
    loadout.review_raw_response = review_raw_response
    loadout.reviewed_at = reviewed_at
    db.commit()
    db.refresh(loadout)
    return loadout_out(loadout, mode)
