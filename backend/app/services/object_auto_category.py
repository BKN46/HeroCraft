from __future__ import annotations

import asyncio
import json
import logging
from contextlib import asynccontextmanager
from collections.abc import AsyncIterator

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..db import release_connection
from ..models import AdminAudit, GameObject, ObjectCategory, ObjectCategoryAssignment, PlayerDiscovery, User
from .llm import LLMObjectCategoryResult, generate_object_category_matches, llm_failure_public_message
from .metrics import increment
from .runtime_logging import log_event, log_exception_event

AUTO_CATEGORY_COST_STEP_DIAMONDS = 1000
AUTO_CATEGORY_BATCH_SIZE = 150

_category_locks: dict[int, asyncio.Lock] = {}
_category_locks_guard = asyncio.Lock()


@asynccontextmanager
async def _locked_auto_category(user_id: int) -> AsyncIterator[None]:
    async with _category_locks_guard:
        lock = _category_locks.get(user_id)
        if lock is None:
            lock = asyncio.Lock()
            _category_locks[user_id] = lock
    async with lock:
        yield


def _chunked(items: list[tuple[int, str]], size: int) -> list[list[tuple[int, str]]]:
    return [items[index:index + size] for index in range(0, len(items), size)]


def auto_category_cost(evaluated_count: int) -> int:
    return max(1, max(0, evaluated_count) // 1000) * AUTO_CATEGORY_COST_STEP_DIAMONDS


def _player_object_names(db: Session, user_id: int) -> list[tuple[int, str]]:
    return [
        (object_id, name)
        for object_id, name in db.execute(
            select(GameObject.id, GameObject.name)
            .join(PlayerDiscovery, PlayerDiscovery.object_id == GameObject.id)
            .where(
                PlayerDiscovery.user_id == user_id,
                GameObject.is_banned.is_(False),
            )
            .order_by(PlayerDiscovery.discovered_at.asc(), PlayerDiscovery.id.asc())
        ).all()
    ]


async def _classify_object_names(
    category_name: str,
    requirement: str,
    objects: list[tuple[int, str]],
    *,
    user_id: int,
    evaluated_count: int,
) -> set[int]:
    matched_ids: set[int] = set()
    for batch_index, batch in enumerate(_chunked(objects, AUTO_CATEGORY_BATCH_SIZE), start=1):
        names = [name for _object_id, name in batch]
        timed = await generate_object_category_matches(
            category_name,
            requirement,
            names,
            user_id=user_id,
            source="player",
            context={
                "batch_index": batch_index,
                "batch_size": len(batch),
                "evaluated_count": evaluated_count,
            },
        )
        result = timed.data
        assert isinstance(result, LLMObjectCategoryResult)
        for matched_index in result.matched_indexes:
            matched_ids.add(batch[matched_index][0])
    return matched_ids


def _ensure_category(db: Session, user_id: int, name: str) -> ObjectCategory:
    category = db.scalar(select(ObjectCategory).where(ObjectCategory.user_id == user_id, ObjectCategory.name == name))
    if category is not None:
        return category
    category = ObjectCategory(user_id=user_id, name=name)
    db.add(category)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        existing = db.scalar(select(ObjectCategory).where(ObjectCategory.user_id == user_id, ObjectCategory.name == name))
        if existing is None:
            raise
        return existing
    return category


def _valid_matched_ids(db: Session, user_id: int, matched_ids: set[int]) -> set[int]:
    if not matched_ids:
        return set()
    return set(
        db.scalars(
            select(PlayerDiscovery.object_id)
            .join(GameObject, GameObject.id == PlayerDiscovery.object_id)
            .where(
                PlayerDiscovery.user_id == user_id,
                PlayerDiscovery.object_id.in_(matched_ids),
                GameObject.is_banned.is_(False),
            )
        ).all()
    )


async def auto_classify_objects(db: Session, user: User, category_name: str, requirement: str) -> dict:
    user_id = user.id
    async with _locked_auto_category(user_id):
        objects = _player_object_names(db, user_id)
        evaluated_count = len(objects)
        cost_diamonds = auto_category_cost(evaluated_count)
        if user.diamonds < cost_diamonds:
            raise HTTPException(status_code=400, detail="钻石不足")
        try:
            release_connection(db, commit=False)
            matched_ids = await _classify_object_names(
                category_name,
                requirement,
                objects,
                user_id=user_id,
                evaluated_count=evaluated_count,
            )
        except (RuntimeError, ValueError) as exc:
            increment("object_category.auto.errors")
            log_exception_event(
                "object_category.auto_llm_failed",
                exc,
                user_id=user_id,
                category_name=category_name,
                evaluated_count=evaluated_count,
            )
            raise HTTPException(
                status_code=502,
                detail=llm_failure_public_message(exc, "自动分类暂时失败，请稍后重试"),
            ) from exc

        user = db.get(User, user_id)
        if user is None:
            raise HTTPException(status_code=401, detail="登录状态已失效")
        if user.diamonds < cost_diamonds:
            raise HTTPException(status_code=400, detail="钻石不足")

        valid_matched_ids = _valid_matched_ids(db, user_id, matched_ids)
        category = _ensure_category(db, user_id, category_name)
        existing_ids = set(
            db.scalars(
                select(ObjectCategoryAssignment.object_id).where(
                    ObjectCategoryAssignment.user_id == user_id,
                    ObjectCategoryAssignment.category_id == category.id,
                )
            ).all()
        )
        assigned_count = 0
        for object_id in sorted(valid_matched_ids):
            if object_id in existing_ids:
                continue
            db.add(ObjectCategoryAssignment(user_id=user_id, object_id=object_id, category_id=category.id))
            assigned_count += 1

        user.diamonds -= cost_diamonds
        db.add(
            AdminAudit(
                admin_user_id=None,
                action="auto_classify_objects",
                target=f"user:{user_id}:category:{category.id}",
                detail_json=json.dumps(
                    {
                        "category_name": category_name,
                        "requirement": requirement,
                        "cost_diamonds": cost_diamonds,
                        "evaluated_count": evaluated_count,
                        "matched_count": len(valid_matched_ids),
                        "assigned_count": assigned_count,
                        "matched_object_ids": sorted(valid_matched_ids),
                    },
                    ensure_ascii=False,
                    sort_keys=True,
                ),
            )
        )
        db.commit()
        db.refresh(category)
        log_event(
            logging.INFO,
            "object_category.auto_success",
            user_id=user_id,
            category_id=category.id,
            evaluated_count=evaluated_count,
            matched_count=len(valid_matched_ids),
            assigned_count=assigned_count,
        )
        increment("object_category.auto.successes")
        return {
            "category": category,
            "cost_diamonds": cost_diamonds,
            "diamonds": user.diamonds,
            "evaluated_count": evaluated_count,
            "matched_count": len(valid_matched_ids),
            "assigned_count": assigned_count,
            "matched_object_ids": sorted(valid_matched_ids),
        }
