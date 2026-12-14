from __future__ import annotations

import json
import logging
from contextlib import contextmanager
from datetime import date
from threading import Lock
from typing import Iterator

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import (
    AdminAudit,
    Bounty,
    BountyClaim,
    BountyTarget,
    BountyTempMaterial,
    BountyTempMaterialUse,
    GameObject,
    Message,
    User,
    utcnow,
)
from .bitmap import has_object
from .language import (
    validate_display_text,
    validate_no_china_sensitive_political_content,
    validate_no_disallowed_adult_content,
)
from .object_bans import ensure_object_not_banned
from .runtime_logging import log_event

BOUNTY_DAILY_PUBLISH_LIMIT = 1
BOUNTY_TARGET_MIN_COUNT = 1
BOUNTY_TARGET_MAX_COUNT = 5
BOUNTY_TEMP_MATERIAL_USES = 3
BOUNTY_STATUS_ACTIVE = "active"
BOUNTY_STATUS_CLAIMED = "claimed"
BOUNTY_STATUS_CANCELLED = "cancelled"
BOUNTY_TEMP_STATUS_ACTIVE = "active"
BOUNTY_TEMP_STATUS_USED_UP = "used_up"

_publisher_locks: dict[int, Lock] = {}
_publisher_locks_guard = Lock()
_bounty_locks: dict[int, Lock] = {}
_bounty_locks_guard = Lock()


@contextmanager
def _locked(lock_map: dict[int, Lock], guard: Lock, key: int) -> Iterator[None]:
    with guard:
        lock = lock_map.get(key)
        if lock is None:
            lock = Lock()
            lock_map[key] = lock
    lock.acquire()
    try:
        yield
    finally:
        lock.release()


def _object_snapshot(obj: GameObject) -> dict[str, object]:
    return {
        "id": obj.id,
        "name": obj.name,
        "emoji": obj.emoji,
        "type": obj.type,
        "description": obj.description,
        "character_summary": obj.character_summary,
        "background": obj.background,
        "specialty": obj.specialty,
        "weakness": obj.weakness,
        "is_banned": obj.is_banned,
        "ban_reason": obj.ban_reason,
        "banned_at": obj.banned_at.isoformat() if obj.banned_at else None,
        "banned_by_user_id": obj.banned_by_user_id,
    }


def normalize_bounty_target_name(value: str) -> str:
    try:
        normalized = validate_display_text(value, "target_name", required=True) or ""
        validate_no_disallowed_adult_content(normalized, "target_name")
        validate_no_china_sensitive_political_content(normalized, "target_name")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="悬赏目标名称无效") from exc
    if len(normalized) > 120:
        raise HTTPException(status_code=400, detail="悬赏目标名称不能超过 120 个字符")
    return normalized


def normalize_bounty_target_names(values: list[str]) -> list[str]:
    normalized: list[str] = []
    seen: set[str] = set()
    for value in values:
        target = normalize_bounty_target_name(value)
        if target in seen:
            continue
        normalized.append(target)
        seen.add(target)
    if not BOUNTY_TARGET_MIN_COUNT <= len(normalized) <= BOUNTY_TARGET_MAX_COUNT:
        raise HTTPException(status_code=400, detail="悬赏目标必须为 1 到 5 个名称")
    return normalized


def bounty_match_key(value: str) -> str:
    return normalize_bounty_target_name(value)


def bounty_publish_count_today(db: Session, user_id: int) -> int:
    return db.scalar(
        select(func.count(Bounty.id)).where(
            Bounty.publisher_user_id == user_id,
            Bounty.publish_date == date.today(),
        )
    ) or 0


def create_bounty(db: Session, user: User, target_names: list[str], reward_diamonds: int) -> Bounty:
    targets = normalize_bounty_target_names(target_names)
    if reward_diamonds < 100 or reward_diamonds > 1_000_000:
        raise HTTPException(status_code=400, detail="悬赏钻石必须在 100 到 1000000 之间")
    with _locked(_publisher_locks, _publisher_locks_guard, user.id):
        db.refresh(user)
        if bounty_publish_count_today(db, user.id) >= BOUNTY_DAILY_PUBLISH_LIMIT:
            raise HTTPException(status_code=429, detail="今日已发布过悬赏")
        if int(getattr(user, "diamonds", 0) or 0) < reward_diamonds:
            raise HTTPException(status_code=400, detail="钻石不足")
        user.diamonds -= reward_diamonds
        now = utcnow()
        bounty = Bounty(
            publisher_user_id=user.id,
            publisher_nickname=user.nickname,
            status=BOUNTY_STATUS_ACTIVE,
            reward_diamonds=reward_diamonds,
            payout_diamonds=(reward_diamonds * 80) // 100,
            publish_date=date.today(),
            created_at=now,
            updated_at=now,
        )
        db.add(bounty)
        db.flush()
        for target in targets:
            db.add(BountyTarget(bounty_id=bounty.id, target_name=target, match_key=target, created_at=now))
        db.commit()
        db.refresh(bounty)
        log_event(
            logging.INFO,
            "bounty.created",
            bounty_id=bounty.id,
            user_id=user.id,
            target_names=targets,
            reward_diamonds=reward_diamonds,
            payout_diamonds=bounty.payout_diamonds,
        )
        return bounty


def _matching_target(db: Session, bounty_id: int, object_name: str) -> BountyTarget | None:
    match_key = bounty_match_key(object_name)
    return db.scalar(
        select(BountyTarget).where(
            BountyTarget.bounty_id == bounty_id,
            BountyTarget.match_key == match_key,
        )
    )


def submit_bounty(db: Session, user: User, bounty_id: int, object_id: int) -> tuple[Bounty, BountyClaim, BountyTempMaterial]:
    with _locked(_bounty_locks, _bounty_locks_guard, bounty_id):
        bounty = db.get(Bounty, bounty_id)
        if bounty is None:
            raise HTTPException(status_code=404, detail="悬赏不存在")
        if bounty.status != BOUNTY_STATUS_ACTIVE:
            raise HTTPException(status_code=409, detail="悬赏已被提交")
        if bounty.publisher_user_id == user.id:
            raise HTTPException(status_code=400, detail="不能提交自己的悬赏")
        if not has_object(db, user.id, object_id):
            raise HTTPException(status_code=403, detail="只能提交自己已发现的对象")
        obj = db.get(GameObject, object_id)
        if obj is None:
            raise HTTPException(status_code=404, detail="对象不存在")
        ensure_object_not_banned(obj, "提交悬赏")
        target = _matching_target(db, bounty.id, obj.name)
        if target is None:
            raise HTTPException(status_code=400, detail="对象名称未精确匹配该悬赏")
        db.refresh(user)
        now = utcnow()
        snapshot_json = json.dumps(_object_snapshot(obj), ensure_ascii=False, sort_keys=True)
        payout = int(bounty.payout_diamonds)
        user.diamonds += payout
        bounty.status = BOUNTY_STATUS_CLAIMED
        bounty.claimer_user_id = user.id
        bounty.claimer_nickname = user.nickname
        bounty.claimed_object_id = obj.id
        bounty.matched_target_name = target.target_name
        bounty.claimed_object_snapshot_json = snapshot_json
        bounty.claimed_at = now
        bounty.updated_at = now
        claim = BountyClaim(
            bounty_id=bounty.id,
            submitter_user_id=user.id,
            submitter_nickname=user.nickname,
            object_id=obj.id,
            matched_target_name=target.target_name,
            payout_diamonds=payout,
            object_snapshot_json=snapshot_json,
            created_at=now,
        )
        temp_material = BountyTempMaterial(
            bounty_id=bounty.id,
            user_id=bounty.publisher_user_id,
            object_id=obj.id,
            object_snapshot_json=snapshot_json,
            total_uses=BOUNTY_TEMP_MATERIAL_USES,
            remaining_uses=BOUNTY_TEMP_MATERIAL_USES,
            status=BOUNTY_TEMP_STATUS_ACTIVE,
            created_at=now,
            updated_at=now,
        )
        db.add(claim)
        db.add(temp_material)
        db.add(
            Message(
                user_id=bounty.publisher_user_id,
                kind="bounty",
                title="悬赏已完成",
                body=f"{user.nickname} 提交了 {obj.emoji} {obj.name}，你获得 3 次临时合成使用权。",
            )
        )
        db.add(
            Message(
                user_id=user.id,
                kind="bounty",
                title="悬赏提交成功",
                body=f"你提交了 {obj.emoji} {obj.name}，获得 {payout} 钻石。",
            )
        )
        db.commit()
        db.refresh(bounty)
        db.refresh(claim)
        db.refresh(temp_material)
        log_event(
            logging.INFO,
            "bounty.claimed",
            bounty_id=bounty.id,
            publisher_user_id=bounty.publisher_user_id,
            submitter_user_id=user.id,
            object_id=obj.id,
            payout_diamonds=payout,
        )
        return bounty, claim, temp_material


def cancel_bounty(db: Session, user: User, bounty_id: int) -> Bounty:
    """Cancel an own active bounty and refund its reserved reward."""
    # Serialize cancellation with publishing for the same player and with a
    # concurrent submitter for the bounty, so the reward is refunded once.
    with _locked(_publisher_locks, _publisher_locks_guard, user.id):
        with _locked(_bounty_locks, _bounty_locks_guard, bounty_id):
            bounty = db.get(Bounty, bounty_id)
            if bounty is None:
                raise HTTPException(status_code=404, detail="悬赏不存在")
            if bounty.publisher_user_id != user.id:
                raise HTTPException(status_code=403, detail="只能撤销自己发布的悬赏")
            if bounty.status != BOUNTY_STATUS_ACTIVE:
                raise HTTPException(status_code=409, detail="只有进行中的悬赏可以撤销")

            db.refresh(user)
            now = utcnow()
            refund = int(bounty.reward_diamonds)
            user.diamonds += refund
            bounty.status = BOUNTY_STATUS_CANCELLED
            bounty.updated_at = now
            db.add(
                AdminAudit(
                    admin_user_id=None,
                    action="bounty_cancelled",
                    target=f"bounty:{bounty.id}",
                    detail_json=json.dumps(
                        {
                            "bounty_id": bounty.id,
                            "publisher_user_id": user.id,
                            "refund_diamonds": refund,
                            "diamonds_after": user.diamonds,
                        },
                        ensure_ascii=False,
                        sort_keys=True,
                    ),
                )
            )
            db.commit()
            db.refresh(bounty)
            log_event(
                logging.INFO,
                "bounty.cancelled",
                bounty_id=bounty.id,
                publisher_user_id=user.id,
                refund_diamonds=refund,
            )
            return bounty


def get_valid_bounty_temp_material(db: Session, user: User, temp_material_id: int, object_id: int) -> tuple[BountyTempMaterial, GameObject]:
    material = db.get(BountyTempMaterial, temp_material_id)
    if material is None or material.user_id != user.id:
        raise HTTPException(status_code=404, detail="临时悬赏材料不存在")
    if material.status != BOUNTY_TEMP_STATUS_ACTIVE or material.remaining_uses <= 0:
        raise HTTPException(status_code=400, detail="临时悬赏材料已用完")
    if material.object_id != object_id:
        raise HTTPException(status_code=400, detail="临时悬赏材料对象已变化")
    obj = db.get(GameObject, object_id)
    if obj is None:
        raise HTTPException(status_code=404, detail="对象不存在")
    ensure_object_not_banned(obj, "临时悬赏材料")
    return material, obj


def consume_bounty_temp_material(
    db: Session,
    user: User,
    temp_material_id: int,
    operation: str,
    result_object_id: int | None,
) -> BountyTempMaterial:
    material = db.get(BountyTempMaterial, temp_material_id)
    if material is None or material.user_id != user.id:
        raise HTTPException(status_code=404, detail="临时悬赏材料不存在")
    if material.status != BOUNTY_TEMP_STATUS_ACTIVE or material.remaining_uses <= 0:
        raise HTTPException(status_code=400, detail="临时悬赏材料已用完")
    material.remaining_uses -= 1
    if material.remaining_uses <= 0:
        material.remaining_uses = 0
        material.status = BOUNTY_TEMP_STATUS_USED_UP
    material.updated_at = utcnow()
    db.add(
        BountyTempMaterialUse(
            temp_material_id=material.id,
            user_id=user.id,
            operation=operation,
            result_object_id=result_object_id,
            remaining_after=material.remaining_uses,
        )
    )
    db.flush()
    log_event(
        logging.INFO,
        "bounty.temp_material_used",
        temp_material_id=material.id,
        bounty_id=material.bounty_id,
        user_id=user.id,
        result_object_id=result_object_id,
        remaining_uses=material.remaining_uses,
    )
    return material
