from __future__ import annotations

import json
from typing import Any

from fastapi import HTTPException
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from ..models import (
    GameObject,
    Loadout,
    ObjectCategory,
    ObjectCategoryAssignment,
    PlayerBitmap,
    PlayerDiscovery,
    PlayerObjectPreference,
    PlazaCraftUse,
    PlazaDisplay,
    User,
)
from .bitmap import has_object, set_object, unset_object
from .bootstrap import grant_initial_objects

PLAYER_OBJECT_STORAGE_LIMIT = 2000
PLAYER_OBJECT_STORAGE_MAX_LIMIT = 20000
OBJECT_STORAGE_PURCHASE_UNIT = 100
OBJECT_STORAGE_PURCHASE_COST_DIAMONDS = 100
PROTECTED_INITIAL_OBJECT_NAMES = {"水", "火", "土", "风"}


def object_storage_bonus(user: User) -> int:
    return max(0, int(getattr(user, "object_storage_bonus", 0) or 0))


def object_storage_limit(user: User) -> int:
    return PLAYER_OBJECT_STORAGE_LIMIT + object_storage_bonus(user)


def player_object_count(db: Session, user_id: int) -> int:
    return db.scalar(select(func.count(PlayerDiscovery.id)).where(PlayerDiscovery.user_id == user_id)) or 0


def player_has_object(db: Session, user_id: int, object_id: int) -> bool:
    return has_object(db, user_id, object_id)


def ensure_can_add_discovery(db: Session, user: User, object_id: int | None = None) -> None:
    if object_id is not None and player_has_object(db, user.id, object_id):
        return
    if player_object_count(db, user.id) >= object_storage_limit(user):
        raise HTTPException(status_code=400, detail="对象库空间已满，请销毁对象后再合成")


def purchase_object_storage_capacity(user: User, amount: int) -> int:
    if amount <= 0:
        raise HTTPException(status_code=400, detail="兑换数量必须大于 0")
    added_capacity = amount * OBJECT_STORAGE_PURCHASE_UNIT
    next_limit = object_storage_limit(user) + added_capacity
    if next_limit > PLAYER_OBJECT_STORAGE_MAX_LIMIT:
        raise HTTPException(status_code=400, detail=f"对象库上限最高为 {PLAYER_OBJECT_STORAGE_MAX_LIMIT}")
    cost = amount * OBJECT_STORAGE_PURCHASE_COST_DIAMONDS
    if user.diamonds < cost:
        raise HTTPException(status_code=400, detail="钻石不足")
    user.diamonds -= cost
    user.object_storage_bonus = object_storage_bonus(user) + added_capacity
    return cost


def grant_discovery(
    db: Session,
    user: User,
    obj: GameObject,
    method: str,
    *,
    ignore_storage_limit: bool = False,
) -> bool:
    if has_object(db, user.id, obj.id):
        return False
    existing = db.scalar(
        select(PlayerDiscovery).where(
            PlayerDiscovery.user_id == user.id,
            PlayerDiscovery.object_id == obj.id,
        )
    )
    if existing is not None:
        set_object(db, user.id, obj.id)
        return False
    if not ignore_storage_limit:
        ensure_can_add_discovery(db, user, obj.id)
    if set_object(db, user.id, obj.id):
        db.add(PlayerDiscovery(user_id=user.id, object_id=obj.id, method=method))
        return True
    return False


def is_protected_initial_object(obj: GameObject) -> bool:
    return obj.type == "element" and obj.name in PROTECTED_INITIAL_OBJECT_NAMES


def _clean_loadout_members(data: dict[str, Any], object_id: int, object_type: str) -> tuple[dict[str, Any], bool, bool]:
    members = data.get("members")
    if not isinstance(members, list):
        return data, False, False
    changed = False
    delete_loadout = False
    next_members: list[dict[str, Any]] = []
    for member in members:
        if not isinstance(member, dict):
            changed = True
            continue
        if object_type == "creature" and int(member.get("character_id") or 0) == object_id:
            changed = True
            delete_loadout = True
            continue
        equipment_ids = member.get("equipment_ids", [])
        if isinstance(equipment_ids, list):
            filtered_equipment = [item for item in equipment_ids if int(item or 0) != object_id]
            if len(filtered_equipment) != len(equipment_ids):
                changed = True
                member = {**member, "equipment_ids": filtered_equipment}
        next_members.append(member)
    return {"members": next_members}, changed, delete_loadout


def cleanup_loadouts_for_removed_object(db: Session, user_id: int, obj: GameObject) -> int:
    changed_count = 0
    rows = db.scalars(select(Loadout).where(Loadout.user_id == user_id)).all()
    for loadout in rows:
        try:
            data = json.loads(loadout.data_json)
        except json.JSONDecodeError:
            db.delete(loadout)
            changed_count += 1
            continue
        next_data, changed, delete_loadout = _clean_loadout_members(data, obj.id, obj.type)
        if not changed:
            continue
        changed_count += 1
        if delete_loadout:
            db.delete(loadout)
        else:
            loadout.data_json = json.dumps(next_data, ensure_ascii=False)
    return changed_count


def destroy_player_object(db: Session, user: User, object_id: int) -> tuple[int, int]:
    discovery = db.scalar(
        select(PlayerDiscovery).where(
            PlayerDiscovery.user_id == user.id,
            PlayerDiscovery.object_id == object_id,
        )
    )
    if discovery is None or not has_object(db, user.id, object_id):
        raise HTTPException(status_code=403, detail="对象尚未被该玩家发现")
    obj = db.get(GameObject, object_id)
    if obj is None:
        raise HTTPException(status_code=404, detail="对象不存在")
    if is_protected_initial_object(obj):
        raise HTTPException(status_code=400, detail="初始基础元素不可销毁")
    assignments = db.scalars(
        select(ObjectCategoryAssignment).where(
            ObjectCategoryAssignment.user_id == user.id,
            ObjectCategoryAssignment.object_id == object_id,
        )
    ).all()
    for assignment in assignments:
        db.delete(assignment)
    display = db.scalar(select(PlazaDisplay).where(PlazaDisplay.user_id == user.id, PlazaDisplay.object_id == object_id))
    if display is not None:
        db.delete(display)
    db.delete(discovery)
    unset_object(db, user.id, object_id)
    changed_loadouts = cleanup_loadouts_for_removed_object(db, user.id, obj)
    user.wish_points = max(0, int(getattr(user, "wish_points", 0) or 0)) + 1
    db.flush()
    return player_object_count(db, user.id), changed_loadouts


def reset_player_objects(db: Session, user: User) -> int:
    db.execute(delete(ObjectCategoryAssignment).where(ObjectCategoryAssignment.user_id == user.id))
    db.execute(delete(ObjectCategory).where(ObjectCategory.user_id == user.id))
    db.execute(delete(PlayerObjectPreference).where(PlayerObjectPreference.user_id == user.id))
    display_ids = select(PlazaDisplay.id).where(PlazaDisplay.user_id == user.id)
    db.execute(update(PlazaCraftUse).where(PlazaCraftUse.plaza_display_id.in_(display_ids)).values(plaza_display_id=None))
    db.execute(delete(PlazaDisplay).where(PlazaDisplay.user_id == user.id))
    db.execute(delete(Loadout).where(Loadout.user_id == user.id))
    db.execute(delete(PlayerDiscovery).where(PlayerDiscovery.user_id == user.id))
    db.execute(delete(PlayerBitmap).where(PlayerBitmap.user_id == user.id))
    db.flush()
    grant_initial_objects(db, user)
    db.flush()
    return player_object_count(db, user.id)
