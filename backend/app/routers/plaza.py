from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db, release_connection
from ..models import GameObject, PlazaDisplay, User
from ..schemas import (
    ObjectType,
    PlazaDisplayListResponse,
    PlazaDisplayOut,
    PlazaDisplaySetRequest,
    PlazaDisplaySort,
    PlazaStatusResponse,
)
from ..security import get_current_user
from ..services.player_objects import player_object_count
from ..services.plaza import (
    PLAZA_READ_RATE_LIMIT_PER_MINUTE,
    PLAZA_REQUIRED_DISCOVERIES,
    PLAZA_WRITE_RATE_LIMIT_PER_MINUTE,
    detach_plaza_display_uses,
    ensure_plaza_unlocked,
    plaza_daily_limit,
    plaza_hotness_subquery,
    plaza_next_purchase_cost,
    plaza_purchases_today,
    plaza_remaining_today,
    plaza_usage_today,
    validate_display_object,
)
from ..services.rate_limit import check_player_rate_limit
from .objects import object_out

router = APIRouter(prefix="/plaza", tags=["plaza"])


def _display_out(
    display: PlazaDisplay,
    obj: GameObject,
    nickname: str,
    hotness: int = 0,
) -> PlazaDisplayOut:
    return PlazaDisplayOut(
        id=display.id,
        user_id=display.user_id,
        nickname=nickname,
        object=object_out(obj),
        hotness=hotness,
        created_at=display.created_at,
        updated_at=display.updated_at,
    )


def _my_display_out(db: Session, user: User) -> PlazaDisplayOut | None:
    hotness = plaza_hotness_subquery()
    row = db.execute(
        select(PlazaDisplay, GameObject, func.coalesce(hotness.c.hotness, 0).label("hotness"))
        .join(GameObject, GameObject.id == PlazaDisplay.object_id)
        .outerjoin(
            hotness,
            (hotness.c.display_user_id == PlazaDisplay.user_id)
            & (hotness.c.display_object_id == PlazaDisplay.object_id),
        )
        .where(PlazaDisplay.user_id == user.id)
    ).first()
    if row is None:
        return None
    display, obj, row_hotness = row
    if obj.is_banned:
        detach_plaza_display_uses(db, display.id)
        db.delete(display)
        db.commit()
        return None
    return _display_out(display, obj, user.nickname, int(row_hotness or 0))


def _status_response(db: Session, user: User, discovered_count: int | None = None) -> PlazaStatusResponse:
    if discovered_count is None:
        discovered_count = player_object_count(db, user.id)
    used_today = plaza_usage_today(db, user.id)
    return PlazaStatusResponse(
        unlocked=discovered_count >= PLAZA_REQUIRED_DISCOVERIES,
        discovered_count=discovered_count,
        required_discoveries=PLAZA_REQUIRED_DISCOVERIES,
        daily_limit=plaza_daily_limit(db, user.id),
        used_today=used_today,
        remaining_today=plaza_remaining_today(db, user.id),
        purchased_today=plaza_purchases_today(db, user.id),
        next_purchase_cost=plaza_next_purchase_cost(db, user.id),
        my_display=_my_display_out(db, user) if discovered_count >= PLAZA_REQUIRED_DISCOVERIES else None,
    )


@router.get("/status", response_model=PlazaStatusResponse)
def plaza_status(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PlazaStatusResponse:
    check_player_rate_limit(user.id, "plaza:read", PLAZA_READ_RATE_LIMIT_PER_MINUTE)
    response = _status_response(db, user)
    release_connection(db, commit=False)
    return response


@router.get("/displays", response_model=PlazaDisplayListResponse)
def plaza_displays(
    query: str = Query(default="", max_length=80),
    type: ObjectType | None = Query(default=None),  # noqa: A002
    sort: PlazaDisplaySort = "hot",
    limit: int = Query(default=24, ge=1, le=50),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PlazaDisplayListResponse:
    check_player_rate_limit(user.id, "plaza:read", PLAZA_READ_RATE_LIMIT_PER_MINUTE)
    if not user.is_admin:
        ensure_plaza_unlocked(db, user)
    hotness = plaza_hotness_subquery()
    conditions = [
        GameObject.is_banned.is_(False),
    ]
    normalized_query = query.strip()
    if normalized_query:
        conditions.append(GameObject.name.contains(normalized_query))
    if type is not None:
        conditions.append(GameObject.type == type)

    base = (
        select(PlazaDisplay, GameObject, User.nickname, func.coalesce(hotness.c.hotness, 0).label("hotness"))
        .join(GameObject, GameObject.id == PlazaDisplay.object_id)
        .join(User, User.id == PlazaDisplay.user_id)
        .outerjoin(
            hotness,
            (hotness.c.display_user_id == PlazaDisplay.user_id)
            & (hotness.c.display_object_id == PlazaDisplay.object_id),
        )
        .where(*conditions)
    )
    total = (
        db.scalar(
            select(func.count(PlazaDisplay.id))
            .join(GameObject, GameObject.id == PlazaDisplay.object_id)
            .join(User, User.id == PlazaDisplay.user_id)
            .where(*conditions)
        )
        or 0
    )
    if sort == "hot":
        base = base.order_by(func.coalesce(hotness.c.hotness, 0).desc(), PlazaDisplay.updated_at.desc(), PlazaDisplay.id.desc())
    else:
        base = base.order_by(PlazaDisplay.updated_at.desc(), PlazaDisplay.id.desc())
    rows = db.execute(base.offset(offset).limit(limit)).all()
    return PlazaDisplayListResponse(
        items=[_display_out(display, obj, nickname, int(row_hotness or 0)) for display, obj, nickname, row_hotness in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.put("/display", response_model=PlazaStatusResponse)
def set_plaza_display(
    payload: PlazaDisplaySetRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PlazaStatusResponse:
    check_player_rate_limit(user.id, "plaza:write", PLAZA_WRITE_RATE_LIMIT_PER_MINUTE)
    discovered_count = ensure_plaza_unlocked(db, user)
    validate_display_object(db, user, payload.object_id)
    display = db.scalar(select(PlazaDisplay).where(PlazaDisplay.user_id == user.id))
    if display is None:
        display = PlazaDisplay(user_id=user.id, object_id=payload.object_id)
        db.add(display)
    else:
        display.object_id = payload.object_id
    db.commit()
    return _status_response(db, user, discovered_count)


@router.delete("/display", response_model=PlazaStatusResponse)
def clear_plaza_display(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PlazaStatusResponse:
    check_player_rate_limit(user.id, "plaza:write", PLAZA_WRITE_RATE_LIMIT_PER_MINUTE)
    discovered_count = ensure_plaza_unlocked(db, user)
    display = db.scalar(select(PlazaDisplay).where(PlazaDisplay.user_id == user.id))
    if display is not None:
        detach_plaza_display_uses(db, display.id)
        db.delete(display)
        db.commit()
    return _status_response(db, user, discovered_count)
