from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import User
from ..schemas import WalletExchangeRequest, WalletExchangeResponse
from ..security import get_current_user
from ..services.battle import reset_daily_counters
from ..services.economy import STAMINA_MAX, exchange_diamonds, stamina_next_recovery_at

router = APIRouter(prefix="/wallet", tags=["wallet"])


@router.post("/exchange", response_model=WalletExchangeResponse)
def exchange_wallet(
    payload: WalletExchangeRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> WalletExchangeResponse:
    reset_daily_counters(user)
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
    )
