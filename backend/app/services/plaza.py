from __future__ import annotations

from datetime import date, timedelta
from threading import Lock
from contextlib import contextmanager
from collections.abc import Iterator

from fastapi import HTTPException
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from ..models import GameObject, PlayerDiscovery, PlazaCraftPurchase, PlazaCraftUse, PlazaDisplay, User
from .economy import utc_now
from .object_bans import ensure_object_not_banned
from .player_objects import player_has_object, player_object_count

PLAZA_REQUIRED_DISCOVERIES = 300
PLAZA_DAILY_CRAFT_LIMIT = 3
PLAZA_CRAFT_PURCHASE_BASE_COST = 1000
PLAZA_HOTNESS_DAYS = 7
PLAZA_READ_RATE_LIMIT_PER_MINUTE = 30
PLAZA_WRITE_RATE_LIMIT_PER_MINUTE = 10

_purchase_locks: dict[int, Lock] = {}
_purchase_locks_guard = Lock()


@contextmanager
def locked_plaza_purchase(user_id: int) -> Iterator[None]:
    with _purchase_locks_guard:
        lock = _purchase_locks.get(user_id)
        if lock is None:
            lock = Lock()
            _purchase_locks[user_id] = lock
    lock.acquire()
    try:
        yield
    finally:
        lock.release()


def plaza_usage_today(db: Session, user_id: int) -> int:
    return (
        db.scalar(
            select(func.count(PlazaCraftUse.id)).where(
                PlazaCraftUse.user_id == user_id,
                PlazaCraftUse.usage_date == date.today(),
                # A provider timeout/invalid LLM response is not a player's
                # consumed attempt, but the row remains for auditability.
                PlazaCraftUse.result_status != "llm_error",
            )
        )
        or 0
    )


def detach_plaza_display_uses(db: Session, display_id: int) -> None:
    db.execute(
        update(PlazaCraftUse)
        .where(PlazaCraftUse.plaza_display_id == display_id)
        .values(plaza_display_id=None)
    )


def plaza_purchases_today(db: Session, user_id: int) -> int:
    return (
        db.scalar(
            select(func.coalesce(func.sum(PlazaCraftPurchase.amount), 0)).where(
                PlazaCraftPurchase.user_id == user_id,
                PlazaCraftPurchase.purchase_date == date.today(),
            )
        )
        or 0
    )


def plaza_daily_limit(db: Session, user_id: int) -> int:
    return PLAZA_DAILY_CRAFT_LIMIT + plaza_purchases_today(db, user_id)


def plaza_remaining_today(db: Session, user_id: int) -> int:
    return max(0, plaza_daily_limit(db, user_id) - plaza_usage_today(db, user_id))


def plaza_craft_purchase_cost(purchases_before: int, amount: int = 1) -> int:
    if amount <= 0:
        raise HTTPException(status_code=400, detail="兑换数量必须大于 0")
    return sum(PLAZA_CRAFT_PURCHASE_BASE_COST * (2 ** (purchases_before + index)) for index in range(amount))


def plaza_next_purchase_cost(db: Session, user_id: int) -> int:
    return plaza_craft_purchase_cost(plaza_purchases_today(db, user_id))


def purchase_plaza_craft_chances(db: Session, user: User, amount: int) -> int:
    ensure_plaza_unlocked(db, user)
    purchases_before = plaza_purchases_today(db, user.id)
    cost = plaza_craft_purchase_cost(purchases_before, amount)
    if user.diamonds < cost:
        raise HTTPException(status_code=400, detail="钻石不足")
    user.diamonds -= cost
    db.add(
        PlazaCraftPurchase(
            user_id=user.id,
            purchase_date=date.today(),
            amount=amount,
            cost_diamonds=cost,
        )
    )
    return cost


def ensure_plaza_unlocked(db: Session, user: User) -> int:
    count = player_object_count(db, user.id)
    if count < PLAZA_REQUIRED_DISCOVERIES:
        raise HTTPException(status_code=403, detail=f"发现 {PLAZA_REQUIRED_DISCOVERIES} 个对象后才能进入广场")
    return count


def ensure_plaza_craft_available(db: Session, user: User) -> None:
    ensure_plaza_unlocked(db, user)
    if plaza_remaining_today(db, user.id) <= 0:
        raise HTTPException(status_code=429, detail="今日广场合成次数已用完")


def hotness_window_start():
    return utc_now() - timedelta(days=PLAZA_HOTNESS_DAYS)


def plaza_hotness_subquery():
    return (
        select(
            PlazaCraftUse.display_user_id.label("display_user_id"),
            PlazaCraftUse.display_object_id.label("display_object_id"),
            func.count(PlazaCraftUse.id).label("hotness"),
        )
        .where(PlazaCraftUse.created_at >= hotness_window_start())
        .group_by(PlazaCraftUse.display_user_id, PlazaCraftUse.display_object_id)
        .subquery()
    )


def get_valid_plaza_display(db: Session, display_id: int, object_id: int, current_user_id: int) -> tuple[PlazaDisplay, GameObject]:
    row = db.execute(
        select(PlazaDisplay, GameObject)
        .join(GameObject, GameObject.id == PlazaDisplay.object_id)
        .where(PlazaDisplay.id == display_id)
    ).first()
    if row is None:
        raise HTTPException(status_code=404, detail="广场展示不存在")
    display, obj = row
    if display.user_id == current_user_id:
        raise HTTPException(status_code=400, detail="不能使用自己的广场展示对象")
    if display.object_id != object_id:
        raise HTTPException(status_code=400, detail="广场展示对象已变化")
    if obj.is_banned:
        raise HTTPException(status_code=400, detail="广场展示对象已封禁")
    if not player_has_object(db, display.user_id, obj.id):
        detach_plaza_display_uses(db, display.id)
        db.delete(display)
        db.flush()
        raise HTTPException(status_code=404, detail="广场展示已失效")
    return display, obj


def validate_display_object(db: Session, user: User, object_id: int) -> GameObject:
    if not player_has_object(db, user.id, object_id):
        raise HTTPException(status_code=403, detail="只能展示自己已发现的对象")
    obj = db.get(GameObject, object_id)
    if obj is None:
        raise HTTPException(status_code=404, detail="对象不存在")
    ensure_object_not_banned(obj, "广场展示")
    return obj
