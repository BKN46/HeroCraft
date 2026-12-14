from __future__ import annotations

import asyncio
import json
import logging
from contextlib import asynccontextmanager
from collections.abc import AsyncIterator
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import release_connection
from ..models import AdminAudit, GameObject, User
from .bitmap import has_object
from .easter_eggs import EASTER_EGG_SOURCE, EASTER_EGG_UNOPENED_REASON
from .language import (
    validate_display_text,
    validate_no_china_sensitive_political_content,
    validate_no_disallowed_adult_content,
)
from .llm import LLMWishResult, generate_wish_result, llm_failure_public_message
from .metrics import increment
from .object_bans import ensure_object_not_banned
from .object_catalog import ObjectCatalogFull, create_game_object
from .player_objects import ensure_can_add_discovery, grant_discovery
from .runtime_logging import log_event, log_exception_event

WISH_LAMP_COST = 200

_wish_locks: dict[int, asyncio.Lock] = {}
_wish_locks_guard = asyncio.Lock()


@asynccontextmanager
async def _locked_wish_user(user_id: int) -> AsyncIterator[None]:
    async with _wish_locks_guard:
        lock = _wish_locks.get(user_id)
        if lock is None:
            lock = asyncio.Lock()
            _wish_locks[user_id] = lock
    async with lock:
        yield


def validate_wish_text(value: str) -> str:
    try:
        wish = validate_display_text(value, "wish", required=True) or ""
        validate_no_disallowed_adult_content(wish, "wish")
        validate_no_china_sensitive_political_content(wish, "wish")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="愿望包含不适合展示的内容，请换一个说法") from exc
    if len(wish) > 20:
        raise HTTPException(status_code=422, detail="愿望最多 20 字")
    return wish


def _audit_system(db: Session, action: str, target: str, detail: dict[str, Any]) -> None:
    db.add(
        AdminAudit(
            admin_user_id=None,
            action=action,
            target=target,
            detail_json=json.dumps(detail, ensure_ascii=False, sort_keys=True),
        )
    )


def _object_from_wish(db: Session, user: User, result: LLMWishResult) -> tuple[GameObject, bool]:
    existing = db.scalar(select(GameObject).where(GameObject.name == result.name, GameObject.type == result.type))
    if existing is not None:
        if existing.source == EASTER_EGG_SOURCE:
            raise HTTPException(status_code=400, detail=EASTER_EGG_UNOPENED_REASON)
        ensure_object_not_banned(existing, "作为神灯结果")
        return existing, False
    try:
        obj = create_game_object(
            db,
            name=result.name or "",
            emoji=result.emoji or "🪔",
            type=result.type or "item",
            description=result.description,
            character_summary=result.character_summary,
            background=result.background,
            specialty=result.specialty,
            weakness=result.weakness,
            source="llm",
            first_discoverer_id=user.id,
            first_discoverer_nickname=user.nickname,
        )
    except ObjectCatalogFull as exc:
        raise HTTPException(status_code=507, detail="对象目录容量已满，暂时无法创建新对象") from exc
    return obj, True


async def make_wish(db: Session, user: User, wish: str) -> dict[str, Any]:
    normalized_wish = validate_wish_text(wish)
    user_id = user.id
    async with _locked_wish_user(user_id):
        if int(getattr(user, "wish_points", 0) or 0) < WISH_LAMP_COST:
            raise HTTPException(status_code=400, detail="许愿值不足")
        ensure_can_add_discovery(db, user)
        release_connection(db, commit=False)
        try:
            timed = await generate_wish_result(
                normalized_wish,
                user_id=user_id,
                source="player",
                context={"cost_wish_points": WISH_LAMP_COST},
            )
        except RuntimeError as exc:
            user = db.get(User, user_id)
            if user is not None:
                _audit_system(
                    db,
                    "wish_lamp_failed",
                    f"user:{user_id}",
                    {
                        "wish": normalized_wish,
                        "reason": str(exc),
                    },
                )
                db.commit()
            increment("wish_lamp.errors")
            log_exception_event("wish_lamp.generation_failed", exc, user_id=user_id)
            raise HTTPException(
                status_code=502,
                detail=llm_failure_public_message(exc, "神灯暂时失灵，请稍后再试"),
            ) from exc

        user = db.get(User, user_id)
        if user is None:
            raise HTTPException(status_code=401, detail="登录状态已失效")
        if int(getattr(user, "wish_points", 0) or 0) < WISH_LAMP_COST:
            raise HTTPException(status_code=400, detail="许愿值不足")
        ensure_can_add_discovery(db, user)
        result = timed.data
        assert isinstance(result, LLMWishResult)
        try:
            result.validate_for_wish(normalized_wish)
        except ValueError as exc:
            _audit_system(
                db,
                "wish_lamp_failed",
                f"user:{user_id}",
                {
                    "wish": normalized_wish,
                    "reason": str(exc),
                    "llm_latency_ms": timed.latency_ms,
                    "llm_raw_response": timed.raw,
                },
            )
            db.commit()
            increment("wish_lamp.errors")
            log_exception_event("wish_lamp.invalid_twist", exc, user_id=user_id)
            raise HTTPException(status_code=502, detail="神灯没有扭出合格结果，请稍后再试") from exc
        obj, first_discovery = _object_from_wish(db, user, result)
        if has_object(db, user.id, obj.id):
            raise HTTPException(status_code=409, detail="你已经拥有神灯扭出的对象，本次未消耗许愿值")
        new_discovery = grant_discovery(db, user, obj, "wish")
        if not new_discovery:
            raise HTTPException(status_code=409, detail="神灯扭出的对象已在你的对象库中，本次未消耗许愿值")
        user.wish_points = int(getattr(user, "wish_points", 0) or 0) - WISH_LAMP_COST
        _audit_system(
            db,
            "wish_lamp_success",
            f"user:{user.id}:object:{obj.id}",
            {
                "wish": normalized_wish,
                "cost_wish_points": WISH_LAMP_COST,
                "wish_points_after": user.wish_points,
                "object_id": obj.id,
                "object_name": obj.name,
                "object_type": obj.type,
                "first_discovery": first_discovery,
                "twist_note": result.twist_note,
                "llm_latency_ms": timed.latency_ms,
                "llm_raw_response": timed.raw,
            },
        )
        db.commit()
        log_event(
            logging.INFO,
            "wish_lamp.success",
            user_id=user.id,
            object_id=obj.id,
            first_discovery=first_discovery,
            latency_ms=timed.latency_ms,
        )
        increment("wish_lamp.successes")
        return {
            "object": obj,
            "cost_wish_points": WISH_LAMP_COST,
            "wish_points": user.wish_points,
            "first_discovery": first_discovery,
            "twist_note": result.twist_note or "",
        }
