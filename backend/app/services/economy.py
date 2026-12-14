from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import HTTPException

from ..models import User

STAMINA_MAX = 30
NEW_PLAYER_PERMANENT_STAMINA = 100
STAMINA_DIAMOND_COST = 100
BATTLE_CHANCE_DIAMOND_COST = 1000
GAME_TIMEZONE = ZoneInfo("Asia/Shanghai")


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def game_date(now: datetime | None = None) -> date:
    if now is None:
        return datetime.now(GAME_TIMEZONE).date()
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now.astimezone(GAME_TIMEZONE).date()


def settle_stamina(user: User, now: datetime | None = None) -> None:
    today = game_date(now)
    if user.stamina is None:
        user.stamina = STAMINA_MAX
    if user.permanent_stamina is None:
        user.permanent_stamina = 0
    user.stamina = max(0, min(STAMINA_MAX, user.stamina))
    user.permanent_stamina = max(0, user.permanent_stamina)
    if user.stamina_date is None:
        user.stamina_date = today
    elif user.stamina_date != today:
        user.stamina = STAMINA_MAX
        user.stamina_date = today


def stamina_refresh_at(user: User, now: datetime | None = None) -> datetime:
    settle_stamina(user, now)
    next_day = user.stamina_date + timedelta(days=1)
    return datetime.combine(next_day, time.min, tzinfo=GAME_TIMEZONE)


def available_stamina(user: User) -> int:
    settle_stamina(user)
    return user.stamina + user.permanent_stamina


def spend_stamina_for_successful_craft(user: User) -> None:
    settle_stamina(user)
    if user.stamina <= 0 and user.permanent_stamina <= 0:
        raise HTTPException(status_code=400, detail="体力不足")
    if user.stamina > 0:
        user.stamina -= 1
        return
    user.permanent_stamina -= 1


def exchange_diamonds(user: User, target: str, amount: int) -> int:
    settle_stamina(user)
    if amount <= 0:
        raise HTTPException(status_code=400, detail="兑换数量必须大于 0")
    if target == "stamina":
        cost = amount * STAMINA_DIAMOND_COST
        if user.diamonds < cost:
            raise HTTPException(status_code=400, detail="钻石不足")
        user.diamonds -= cost
        user.permanent_stamina += amount
        return cost
    if target == "battle_chance":
        cost = amount * BATTLE_CHANCE_DIAMOND_COST
        if user.diamonds < cost:
            raise HTTPException(status_code=400, detail="钻石不足")
        user.diamonds -= cost
        user.battle_chances += amount
        return cost
    raise HTTPException(status_code=400, detail="兑换目标无效")
