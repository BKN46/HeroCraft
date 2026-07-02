from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import User
from ..schemas import DailyContestSubmitRequest, DailyContestSubmitResponse, DailyContestTodayResponse
from ..security import get_current_user
from ..services.daily_contest import daily_contest_response, ensure_daily_contest, submit_daily_contest_object

router = APIRouter(prefix="/daily-contest", tags=["daily-contest"])


@router.get("/today", response_model=DailyContestTodayResponse)
async def today_daily_contest(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DailyContestTodayResponse:
    user_id = user.id
    contest = await ensure_daily_contest(db)
    return DailyContestTodayResponse(**daily_contest_response(db, contest, user_id))


@router.post("/submit", response_model=DailyContestSubmitResponse)
async def submit_daily_contest(
    payload: DailyContestSubmitRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DailyContestSubmitResponse:
    result = await submit_daily_contest_object(db, user, payload.object_id)
    return DailyContestSubmitResponse(**result)
