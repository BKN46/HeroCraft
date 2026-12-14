from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db, release_connection
from ..models import Bounty, BountyClaim, BountyTarget, BountyTempMaterial, GameObject, User
from ..schemas import (
    BountyCreateRequest,
    BountyCancelResponse,
    BountyListResponse,
    BountyMineResponse,
    BountyOut,
    BountyStatusResponse,
    BountySubmitRequest,
    BountySubmitResponse,
    BountyTempMaterialOut,
)
from ..security import get_current_user
from ..services.bounties import (
    BOUNTY_DAILY_PUBLISH_LIMIT,
    BOUNTY_STATUS_ACTIVE,
    BOUNTY_TEMP_STATUS_ACTIVE,
    bounty_publish_count_today,
    cancel_bounty,
    create_bounty,
    normalize_bounty_target_name,
    submit_bounty,
)
from .objects import object_out

router = APIRouter(prefix="/bounties", tags=["bounties"])


def _target_names(db: Session, bounty_id: int) -> list[str]:
    return list(
        db.scalars(
            select(BountyTarget.target_name)
            .where(BountyTarget.bounty_id == bounty_id)
            .order_by(BountyTarget.id.asc())
        ).all()
    )


def _bounty_out(db: Session, bounty: Bounty, viewer_user_id: int | None = None) -> BountyOut:
    claimed_object = db.get(GameObject, bounty.claimed_object_id) if bounty.claimed_object_id else None
    return BountyOut(
        id=bounty.id,
        publisher_user_id=bounty.publisher_user_id,
        publisher_nickname=bounty.publisher_nickname,
        status=bounty.status,
        target_names=_target_names(db, bounty.id),
        reward_diamonds=bounty.reward_diamonds,
        payout_diamonds=bounty.payout_diamonds,
        claimer_user_id=bounty.claimer_user_id,
        claimer_nickname=bounty.claimer_nickname,
        claimed_object=object_out(claimed_object, viewer_user_id=viewer_user_id) if claimed_object else None,
        matched_target_name=bounty.matched_target_name,
        claimed_at=bounty.claimed_at,
        created_at=bounty.created_at,
        updated_at=bounty.updated_at,
    )


def _temp_material_out(material: BountyTempMaterial, obj: GameObject, viewer_user_id: int | None = None) -> BountyTempMaterialOut:
    return BountyTempMaterialOut(
        id=material.id,
        bounty_id=material.bounty_id,
        object=object_out(obj, viewer_user_id=viewer_user_id),
        remaining_uses=material.remaining_uses,
        total_uses=material.total_uses,
        status=material.status,
        created_at=material.created_at,
        updated_at=material.updated_at,
    )


def _list_response(db: Session, rows: list[Bounty], total: int, limit: int, offset: int, viewer_user_id: int) -> BountyListResponse:
    return BountyListResponse(
        items=[_bounty_out(db, bounty, viewer_user_id=viewer_user_id) for bounty in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/status", response_model=BountyStatusResponse)
def bounty_status(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BountyStatusResponse:
    published_today = bounty_publish_count_today(db, user.id)
    rows = db.execute(
        select(BountyTempMaterial, GameObject)
        .join(GameObject, GameObject.id == BountyTempMaterial.object_id)
        .where(
            BountyTempMaterial.user_id == user.id,
            BountyTempMaterial.status == BOUNTY_TEMP_STATUS_ACTIVE,
            BountyTempMaterial.remaining_uses > 0,
        )
        .order_by(BountyTempMaterial.updated_at.desc(), BountyTempMaterial.id.desc())
    ).all()
    response = BountyStatusResponse(
        publish_limit=BOUNTY_DAILY_PUBLISH_LIMIT,
        published_today=published_today,
        remaining_today=max(0, BOUNTY_DAILY_PUBLISH_LIMIT - published_today),
        temp_materials=[_temp_material_out(material, obj, user.id) for material, obj in rows],
    )
    release_connection(db, commit=False)
    return response


@router.get("", response_model=BountyListResponse)
def list_bounties(
    query: str = Query(default="", max_length=120),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BountyListResponse:
    conditions = [Bounty.status == BOUNTY_STATUS_ACTIVE]
    normalized_query = query.strip()
    if normalized_query:
        target_name = normalize_bounty_target_name(normalized_query)
        matching_bounties = select(BountyTarget.bounty_id).where(BountyTarget.target_name.contains(target_name))
        conditions.append(Bounty.id.in_(matching_bounties))
    total = db.scalar(select(func.count(Bounty.id)).where(*conditions)) or 0
    rows = db.scalars(
        select(Bounty)
        .where(*conditions)
        .order_by(Bounty.created_at.desc(), Bounty.id.desc())
        .offset(offset)
        .limit(limit)
    ).all()
    return _list_response(db, rows, total, limit, offset, user.id)


@router.get("/mine", response_model=BountyMineResponse)
def my_bounties(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BountyMineResponse:
    published_conditions = [Bounty.publisher_user_id == user.id]
    published_total = db.scalar(select(func.count(Bounty.id)).where(*published_conditions)) or 0
    published_rows = db.scalars(
        select(Bounty)
        .where(*published_conditions)
        .order_by(Bounty.created_at.desc(), Bounty.id.desc())
        .offset(offset)
        .limit(limit)
    ).all()
    completed_bounty_ids = select(BountyClaim.bounty_id).where(BountyClaim.submitter_user_id == user.id)
    completed_total = db.scalar(select(func.count(Bounty.id)).where(Bounty.id.in_(completed_bounty_ids))) or 0
    completed_rows = db.scalars(
        select(Bounty)
        .where(Bounty.id.in_(completed_bounty_ids))
        .order_by(Bounty.claimed_at.desc(), Bounty.id.desc())
        .offset(offset)
        .limit(limit)
    ).all()
    return BountyMineResponse(
        published=_list_response(db, published_rows, published_total, limit, offset, user.id),
        completed=_list_response(db, completed_rows, completed_total, limit, offset, user.id),
    )


@router.post("", response_model=BountyOut)
def create_bounty_route(
    payload: BountyCreateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BountyOut:
    bounty = create_bounty(db, user, payload.target_names, payload.reward_diamonds)
    return _bounty_out(db, bounty, viewer_user_id=user.id)


@router.post("/{bounty_id}/submit", response_model=BountySubmitResponse)
def submit_bounty_route(
    bounty_id: int,
    payload: BountySubmitRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BountySubmitResponse:
    bounty, claim, _temp_material = submit_bounty(db, user, bounty_id, payload.object_id)
    return BountySubmitResponse(
        bounty=_bounty_out(db, bounty, viewer_user_id=user.id),
        payout_diamonds=claim.payout_diamonds,
        diamonds=user.diamonds,
    )


@router.delete("/{bounty_id}", response_model=BountyCancelResponse)
def cancel_bounty_route(
    bounty_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BountyCancelResponse:
    bounty = cancel_bounty(db, user, bounty_id)
    return BountyCancelResponse(
        bounty=_bounty_out(db, bounty, viewer_user_id=user.id),
        diamonds=user.diamonds,
    )
