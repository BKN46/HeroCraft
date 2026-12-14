from __future__ import annotations

import json
import secrets
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import AdminAudit, RedemptionCode, RedemptionCodeBatch, User
from ..schemas import (
    AdminCodeBatchOut,
    AdminCodeBatchRequest,
    AdminCodeBatchResponse,
    AdminCodeListResponse,
    AdminCodeOut,
    AdminDisableCodeRequest,
    RedeemRequest,
    RedeemResponse,
)
from ..security import get_current_user, require_admin
from ..services.battle import reset_daily_counters
from ..services.economy import settle_stamina

router = APIRouter(tags=["redemption"])


def _utc(moment: datetime) -> datetime:
    if moment.tzinfo is None:
        return moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


@router.post("/codes/redeem", response_model=RedeemResponse)
def redeem_code(
    payload: RedeemRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RedeemResponse:
    reset_daily_counters(user)
    settle_stamina(user)
    code = db.scalar(select(RedemptionCode).where(RedemptionCode.code == payload.code.strip().upper()))
    now = datetime.now(timezone.utc)
    if not code or code.disabled:
        raise HTTPException(status_code=404, detail="兑换码无效")
    batch = db.scalar(select(RedemptionCodeBatch).where(RedemptionCodeBatch.batch == code.batch))
    if batch and batch.disabled:
        raise HTTPException(status_code=404, detail="兑换码无效")
    if code.redeemed_by_user_id is not None:
        raise HTTPException(status_code=409, detail="兑换码已被使用")
    if code.expires_at and _utc(code.expires_at) < now:
        raise HTTPException(status_code=400, detail="兑换码已过期")
    result = db.execute(
        update(RedemptionCode)
        .where(
            RedemptionCode.id == code.id,
            RedemptionCode.redeemed_by_user_id.is_(None),
            RedemptionCode.disabled.is_(False),
        )
        .values(redeemed_by_user_id=user.id, redeemed_at=now)
    )
    if result.rowcount != 1:
        db.rollback()
        raise HTTPException(status_code=409, detail="兑换码已被使用")
    user.diamonds += code.reward_diamonds
    db.commit()
    return RedeemResponse(
        reward_diamonds=code.reward_diamonds,
        diamonds=user.diamonds,
        stamina=user.stamina,
        permanent_stamina=user.permanent_stamina,
        battle_chances=user.battle_chances,
    )


@router.post("/admin/codes/batches", response_model=AdminCodeBatchResponse)
def create_code_batch(
    payload: AdminCodeBatchRequest,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminCodeBatchResponse:
    existing_batch = db.scalar(select(RedemptionCodeBatch).where(RedemptionCodeBatch.batch == payload.batch))
    if existing_batch:
        raise HTTPException(status_code=409, detail="批次已存在")
    db.add(
        RedemptionCodeBatch(
            batch=payload.batch,
            note=payload.note,
            reward_chances=max(1, payload.reward_diamonds // 1000),
            reward_diamonds=payload.reward_diamonds,
            count=payload.count,
            expires_at=payload.expires_at,
            created_by_user_id=admin.id,
        )
    )
    codes: list[str] = []
    for _ in range(payload.count):
        code_value = f"HC-{secrets.token_urlsafe(8).upper().replace('-', 'X').replace('_', 'Y')}"
        db.add(
            RedemptionCode(
                batch=payload.batch,
                code=code_value,
                reward_chances=max(1, payload.reward_diamonds // 1000),
                reward_diamonds=payload.reward_diamonds,
                expires_at=payload.expires_at,
            )
        )
        codes.append(code_value)
    db.add(
        AdminAudit(
            admin_user_id=admin.id,
            action="create_code_batch",
            target=payload.batch,
            detail_json=json.dumps(
                {"count": payload.count, "reward_diamonds": payload.reward_diamonds, "note": payload.note},
                ensure_ascii=False,
                sort_keys=True,
            ),
        )
    )
    db.commit()
    return AdminCodeBatchResponse(batch=payload.batch, codes=codes)


def _code_out(item: RedemptionCode) -> AdminCodeOut:
    return AdminCodeOut(
        id=item.id,
        batch=item.batch,
        code=item.code,
        reward_chances=item.reward_chances,
        reward_diamonds=item.reward_diamonds,
        redeemed_by_user_id=item.redeemed_by_user_id,
        redeemed_at=item.redeemed_at,
        expires_at=item.expires_at,
        disabled=item.disabled,
        created_at=item.created_at,
    )


@router.get("/admin/codes", response_model=AdminCodeListResponse)
def list_codes(
    batch: str | None = None,
    status: str = Query(default="all", pattern="^(all|available|redeemed|disabled|expired)$"),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminCodeListResponse:
    now = datetime.now(timezone.utc)
    query = select(RedemptionCode)
    count_query = select(func.count(RedemptionCode.id))
    conditions = []
    if batch:
        conditions.append(RedemptionCode.batch == batch)
    if status == "available":
        conditions.extend(
            [
                RedemptionCode.disabled.is_(False),
                RedemptionCode.redeemed_by_user_id.is_(None),
            ]
        )
    elif status == "redeemed":
        conditions.append(RedemptionCode.redeemed_by_user_id.is_not(None))
    elif status == "disabled":
        conditions.append(RedemptionCode.disabled.is_(True))
    elif status == "expired":
        conditions.append(RedemptionCode.expires_at.is_not(None))
        conditions.append(RedemptionCode.expires_at < now)
    for condition in conditions:
        query = query.where(condition)
        count_query = count_query.where(condition)
    rows = db.scalars(query.order_by(RedemptionCode.id.desc()).offset(offset).limit(limit)).all()
    return AdminCodeListResponse(
        items=[_code_out(item) for item in rows],
        total=db.scalar(count_query) or 0,
        limit=limit,
        offset=offset,
    )


@router.get("/admin/codes/batches", response_model=list[AdminCodeBatchOut])
def list_code_batches(
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[AdminCodeBatchOut]:
    rows = db.scalars(select(RedemptionCodeBatch).order_by(RedemptionCodeBatch.id.desc()).limit(200)).all()
    return [
        AdminCodeBatchOut(
            id=item.id,
            batch=item.batch,
            note=item.note,
            reward_chances=item.reward_chances,
            reward_diamonds=item.reward_diamonds,
            count=item.count,
            expires_at=item.expires_at,
            disabled=item.disabled,
            created_at=item.created_at,
        )
        for item in rows
    ]


@router.patch("/admin/codes/{code_id}", response_model=AdminCodeOut)
def disable_code(
    code_id: int,
    payload: AdminDisableCodeRequest,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminCodeOut:
    code = db.get(RedemptionCode, code_id)
    if not code:
        raise HTTPException(status_code=404, detail="兑换码不存在")
    code.disabled = payload.disabled
    db.add(
        AdminAudit(
            admin_user_id=admin.id,
            action="set_code_disabled",
            target=f"code:{code.id}",
            detail_json=json.dumps({"disabled": payload.disabled}, sort_keys=True),
        )
    )
    db.commit()
    db.refresh(code)
    return _code_out(code)


@router.patch("/admin/codes/batches/{batch}", response_model=AdminCodeBatchOut)
def disable_code_batch(
    batch: str,
    payload: AdminDisableCodeRequest,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminCodeBatchOut:
    batch_row = db.scalar(select(RedemptionCodeBatch).where(RedemptionCodeBatch.batch == batch))
    if not batch_row:
        raise HTTPException(status_code=404, detail="批次不存在")
    batch_row.disabled = payload.disabled
    for code in db.scalars(select(RedemptionCode).where(RedemptionCode.batch == batch)).all():
        code.disabled = payload.disabled
    db.add(
        AdminAudit(
            admin_user_id=admin.id,
            action="set_code_batch_disabled",
            target=f"batch:{batch}",
            detail_json=json.dumps({"disabled": payload.disabled}, sort_keys=True),
        )
    )
    db.commit()
    db.refresh(batch_row)
    return AdminCodeBatchOut(
        id=batch_row.id,
        batch=batch_row.batch,
        note=batch_row.note,
        reward_chances=batch_row.reward_chances,
        reward_diamonds=batch_row.reward_diamonds,
        count=batch_row.count,
        expires_at=batch_row.expires_at,
        disabled=batch_row.disabled,
        created_at=batch_row.created_at,
    )
