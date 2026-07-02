from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import User
from ..schemas import WalletExchangeRequest, WalletExchangeResponse
from ..security import get_current_user
from ..services.battle import reset_daily_counters
from ..services.economy import STAMINA_MAX, exchange_diamonds, stamina_next_recovery_at
from ..services.plaza import (
    PLAZA_WRITE_RATE_LIMIT_PER_MINUTE,
    plaza_daily_limit,
    locked_plaza_purchase,
    plaza_next_purchase_cost,
    plaza_purchases_today,
    plaza_remaining_today,
    plaza_usage_today,
    purchase_plaza_craft_chances,
)
from ..services.rate_limit import check_player_rate_limit

router = APIRouter(prefix="/wallet", tags=["wallet"])


@router.post("/exchange", response_model=WalletExchangeResponse)
def exchange_wallet(
    payload: WalletExchangeRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> WalletExchangeResponse:
    reset_daily_counters(user)
    if payload.target == "plaza_craft":
        check_player_rate_limit(user.id, "plaza:write", PLAZA_WRITE_RATE_LIMIT_PER_MINUTE)
        with locked_plaza_purchase(user.id):
            cost = purchase_plaza_craft_chances(db, user, payload.amount)
            db.commit()
    else:
        cost = exchange_diamonds(user, payload.target, payload.amount)
        db.commit()
    return WalletExchangeResponse(
        target=payload.target,
        amount=payload.amount,
        cost_diamonds=cost,
        diamonds=user.diamonds,
        stamina=user.stamina,
        stamina_max=STAMINA_MAX,
        stamina_next_recovery_at=stamina_next_recovery_at(user),
        battle_chances=user.battle_chances,
        plaza_craft_daily_limit=plaza_daily_limit(db, user.id),
        plaza_craft_used_today=plaza_usage_today(db, user.id),
        plaza_craft_remaining_today=plaza_remaining_today(db, user.id),
        plaza_craft_purchased_today=plaza_purchases_today(db, user.id),
        plaza_craft_next_cost=plaza_next_purchase_cost(db, user.id),
    )
