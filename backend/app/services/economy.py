from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import HTTPException

from ..models import User

STAMINA_MAX = 30
STAMINA_RECOVERY_SECONDS = 3 * 60
STAMINA_RESERVE_MAX = 60
STAMINA_RESERVE_RECOVERY_SECONDS = 10 * 60
STAMINA_DIAMOND_COST = 100
BATTLE_CHANCE_DIAMOND_COST = 1000


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def as_utc(moment: datetime | None) -> datetime:
    if moment is None:
        return utc_now()
    if moment.tzinfo is None:
        return moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def settle_stamina(user: User, now: datetime | None = None) -> None:
    current = now or utc_now()
    if user.stamina is None:
        user.stamina = STAMINA_MAX
    if user.stamina_reserve is None:
        user.stamina_reserve = 0
    if user.stamina_updated_at is None:
        user.stamina_updated_at = current
    user.stamina = max(0, min(STAMINA_MAX, user.stamina))
    user.stamina_reserve = max(0, min(STAMINA_RESERVE_MAX, user.stamina_reserve))
    if user.stamina >= STAMINA_MAX and user.stamina_reserve >= STAMINA_RESERVE_MAX:
        user.stamina = STAMINA_MAX
        user.stamina_reserve = STAMINA_RESERVE_MAX
        user.stamina_updated_at = current
        return

    updated_at = as_utc(user.stamina_updated_at)
    elapsed = int((current - updated_at).total_seconds())
    if elapsed <= 0:
        return

    if user.stamina < STAMINA_MAX:
        recovered = min(STAMINA_MAX - user.stamina, elapsed // STAMINA_RECOVERY_SECONDS)
        if recovered <= 0:
            return
        user.stamina += recovered
        updated_at = updated_at + timedelta(seconds=recovered * STAMINA_RECOVERY_SECONDS)
        elapsed = int((current - updated_at).total_seconds())

    if user.stamina >= STAMINA_MAX:
        user.stamina = STAMINA_MAX
        if user.stamina_reserve < STAMINA_RESERVE_MAX and elapsed >= STAMINA_RESERVE_RECOVERY_SECONDS:
            reserve_recovered = min(STAMINA_RESERVE_MAX - user.stamina_reserve, elapsed // STAMINA_RESERVE_RECOVERY_SECONDS)
            user.stamina_reserve += reserve_recovered
            updated_at = updated_at + timedelta(seconds=reserve_recovered * STAMINA_RESERVE_RECOVERY_SECONDS)
        if user.stamina_reserve >= STAMINA_RESERVE_MAX:
            user.stamina_reserve = STAMINA_RESERVE_MAX
            user.stamina_updated_at = current
        else:
            user.stamina_updated_at = updated_at
    else:
        user.stamina_updated_at = updated_at


def stamina_next_recovery_at(user: User, now: datetime | None = None) -> datetime | None:
    settle_stamina(user, now)
    if user.stamina >= STAMINA_MAX:
        return None
    return as_utc(user.stamina_updated_at) + timedelta(seconds=STAMINA_RECOVERY_SECONDS)


def stamina_reserve_next_recovery_at(user: User, now: datetime | None = None) -> datetime | None:
    settle_stamina(user, now)
    if user.stamina < STAMINA_MAX or user.stamina_reserve >= STAMINA_RESERVE_MAX:
        return None
    return as_utc(user.stamina_updated_at) + timedelta(seconds=STAMINA_RESERVE_RECOVERY_SECONDS)


def available_stamina(user: User) -> int:
    settle_stamina(user)
    return user.stamina + user.stamina_reserve


def spend_stamina_for_successful_craft(user: User) -> None:
    settle_stamina(user)
    if user.stamina <= 0 and user.stamina_reserve <= 0:
        raise HTTPException(status_code=400, detail="体力不足")
    if user.stamina_reserve > 0:
        user.stamina_reserve -= 1
        if user.stamina >= STAMINA_MAX:
            user.stamina_updated_at = utc_now()
        return
    user.stamina -= 1
    if user.stamina == STAMINA_MAX - 1:
        user.stamina_updated_at = utc_now()


def exchange_diamonds(user: User, target: str, amount: int) -> int:
    settle_stamina(user)
    if amount <= 0:
        raise HTTPException(status_code=400, detail="兑换数量必须大于 0")
    if target == "stamina":
        if user.stamina + amount > STAMINA_MAX:
            raise HTTPException(status_code=400, detail="体力不能超过上限")
        cost = amount * STAMINA_DIAMOND_COST
        if user.diamonds < cost:
            raise HTTPException(status_code=400, detail="钻石不足")
        user.diamonds -= cost
        user.stamina += amount
        if user.stamina >= STAMINA_MAX:
            user.stamina = STAMINA_MAX
            user.stamina_updated_at = utc_now()
        return cost
    if target == "battle_chance":
        cost = amount * BATTLE_CHANCE_DIAMOND_COST
        if user.diamonds < cost:
            raise HTTPException(status_code=400, detail="钻石不足")
        user.diamonds -= cost
        user.battle_chances += amount
        return cost
    raise HTTPException(status_code=400, detail="兑换目标无效")
