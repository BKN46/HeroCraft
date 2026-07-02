from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from typing import Literal

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import release_connection
from ..models import GameObject, PlazaCraftUse, Recipe, User
from .bitmap import has_object
from .llm import LLMObjectResult, generate_craft_result
from .language import to_simplified_text
from .metrics import increment, observe
from .object_bans import ensure_object_not_banned
from .object_catalog import ObjectCatalogFull, create_game_object
from .economy import settle_stamina, spend_stamina_for_successful_craft
from .player_objects import ensure_can_add_discovery, grant_discovery
from .plaza import (
    PLAZA_WRITE_RATE_LIMIT_PER_MINUTE,
    ensure_plaza_craft_available,
    get_valid_plaza_display,
    plaza_remaining_today,
)
from .rate_limit import check_player_rate_limit
from .runtime_logging import log_event, log_exception_event

CraftOperation = Literal["add", "subtract"]
RecipeCacheKey = tuple[str, int, int]


@dataclass(frozen=True)
class RecipeCacheValue:
    failed: bool
    result_object_id: int | None
    failure_reason: str | None


@dataclass(frozen=True)
class PlazaIngredientInput:
    owned_object_id: int
    plaza_object_id: int
    plaza_display_id: int


recipe_cache: dict[RecipeCacheKey, RecipeCacheValue] = {}
recipe_locks: dict[RecipeCacheKey, asyncio.Lock] = {}
locks_guard = asyncio.Lock()


def normalize_pair(a_id: int, b_id: int) -> tuple[int, int]:
    return tuple(sorted((a_id, b_id)))  # type: ignore[return-value]


def recipe_cache_key(operation: CraftOperation, a_id: int, b_id: int) -> RecipeCacheKey:
    if operation == "add":
        left, right = normalize_pair(a_id, b_id)
        return (operation, left, right)
    return (operation, a_id, b_id)


def load_recipe_cache(db: Session) -> None:
    recipe_cache.clear()
    for recipe in db.scalars(select(Recipe)).all():
        operation = recipe.operation if recipe.operation in {"add", "subtract"} else "add"
        key = recipe_cache_key(operation, recipe.ingredient_a_id, recipe.ingredient_b_id)  # type: ignore[arg-type]
        recipe_cache[key] = RecipeCacheValue(
            failed=recipe.failed,
            result_object_id=recipe.result_object_id,
            failure_reason=to_simplified_text(recipe.failure_reason),
        )


async def _get_lock(key: RecipeCacheKey) -> asyncio.Lock:
    async with locks_guard:
        lock = recipe_locks.get(key)
        if lock is None:
            lock = asyncio.Lock()
            recipe_locks[key] = lock
        return lock


def _get_discovered_object(db: Session, user: User, object_id: int) -> GameObject:
    if not has_object(db, user.id, object_id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="对象尚未被该玩家发现")
    obj = db.get(GameObject, object_id)
    if not obj:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="对象不存在")
    return obj


def _safe_expunge(db: Session, *objects: GameObject) -> None:
    for obj in {id(item): item for item in objects}.values():
        if obj in db:
            db.expunge(obj)


def _object_from_llm(db: Session, user: User, result: LLMObjectResult) -> tuple[GameObject, bool]:
    existing = db.scalar(select(GameObject).where(GameObject.name == result.name, GameObject.type == result.type))
    if existing:
        ensure_object_not_banned(existing, "作为合成结果")
        return existing, False
    try:
        obj = create_game_object(
            db,
            name=result.name or "",
            emoji=result.emoji or "✨",
            type=result.type or "item",
            description=result.description,
            character_summary=result.character_summary,
            background=result.background,
            specialty=result.specialty,
            weakness=result.weakness,
            first_discoverer_id=user.id,
            first_discoverer_nickname=user.nickname,
        )
    except ObjectCatalogFull as exc:
        raise HTTPException(status_code=507, detail="对象目录容量已满，暂时无法创建新对象") from exc
    return obj, True


def _banned_result_failure_reason(obj: GameObject) -> str:
    if obj.ban_reason:
        return f"{obj.name}已被封禁，无法作为合成结果：{obj.ban_reason}"
    return f"{obj.name}已被封禁，无法作为合成结果"


def _response_from_cache(db: Session, user: User, cache_value: RecipeCacheValue) -> tuple[GameObject | None, bool, str | None]:
    if cache_value.failed or cache_value.result_object_id is None:
        return None, False, cache_value.failure_reason
    obj = db.get(GameObject, cache_value.result_object_id)
    if not obj:
        raise HTTPException(status_code=500, detail="合成缓存指向的对象不存在")
    if obj.is_banned:
        return None, False, _banned_result_failure_reason(obj)
    new_discovery = grant_discovery(db, user, obj, "recipe_cache")
    return obj, new_discovery, None


def _record_plaza_use(
    db: Session,
    user: User,
    plaza_input: PlazaIngredientInput | None,
    operation: CraftOperation,
) -> PlazaCraftUse | None:
    if plaza_input is None:
        return None
    check_player_rate_limit(user.id, "plaza:write", PLAZA_WRITE_RATE_LIMIT_PER_MINUTE)
    ensure_plaza_craft_available(db, user)
    display, _plaza_obj = get_valid_plaza_display(db, plaza_input.plaza_display_id, plaza_input.plaza_object_id, user.id)
    record = PlazaCraftUse(
        user_id=user.id,
        display_user_id=display.user_id,
        display_object_id=display.object_id,
        plaza_display_id=display.id,
        operation=operation,
        result_status="pending",
    )
    db.add(record)
    db.flush()
    return record


def _finish_plaza_use(
    db: Session,
    record: PlazaCraftUse | None,
    result_status: str,
    result_object_id: int | None = None,
) -> None:
    if record is None:
        return
    record.result_status = result_status
    record.result_object_id = result_object_id
    db.flush()


def _reload_plaza_use(db: Session, record: PlazaCraftUse | None) -> PlazaCraftUse | None:
    if record is None:
        return None
    return db.get(PlazaCraftUse, record.id)


def _plaza_remaining_for_response(db: Session, user_id: int, record: PlazaCraftUse | None) -> int | None:
    return plaza_remaining_today(db, user_id) if record is not None else None


def _get_ingredients(
    db: Session,
    user: User,
    key: RecipeCacheKey,
    plaza_input: PlazaIngredientInput | None,
) -> tuple[GameObject, GameObject]:
    if plaza_input is None:
        return _get_discovered_object(db, user, key[1]), _get_discovered_object(db, user, key[2])
    owned_id = plaza_input.owned_object_id
    plaza_id = plaza_input.plaza_object_id
    if key[1] == owned_id and key[2] == plaza_id:
        owned = _get_discovered_object(db, user, owned_id)
        _display, plaza_obj = get_valid_plaza_display(db, plaza_input.plaza_display_id, plaza_id, user.id)
        return owned, plaza_obj
    if key[1] == plaza_id and key[2] == owned_id:
        _display, plaza_obj = get_valid_plaza_display(db, plaza_input.plaza_display_id, plaza_id, user.id)
        owned = _get_discovered_object(db, user, owned_id)
        return plaza_obj, owned
    raise HTTPException(status_code=400, detail="广场合成材料无效")


def _validate_ingredients_after_generation(
    db: Session,
    user: User,
    key: RecipeCacheKey,
    plaza_input: PlazaIngredientInput | None,
) -> None:
    if plaza_input is None:
        if not has_object(db, user.id, key[1]) or not has_object(db, user.id, key[2]):
            raise HTTPException(status_code=403, detail="对象尚未被该玩家发现")
        return
    if not has_object(db, user.id, plaza_input.owned_object_id):
        raise HTTPException(status_code=403, detail="对象尚未被该玩家发现")


async def craft_objects(
    db: Session,
    user: User,
    ingredient_ids: list[int],
    operation: CraftOperation = "add",
    plaza_input: PlazaIngredientInput | None = None,
) -> dict:
    user_id = user.id
    settle_stamina(user)
    if operation not in {"add", "subtract"}:
        raise HTTPException(status_code=400, detail="合成操作无效")
    plaza_use = _record_plaza_use(db, user, plaza_input, operation)
    key = recipe_cache_key(operation, ingredient_ids[0], ingredient_ids[1])
    a, b = _get_ingredients(db, user, key, plaza_input)
    ensure_object_not_banned(a, "合成")
    ensure_object_not_banned(b, "合成")

    cached = recipe_cache.get(key)
    if cached:
        increment("craft.cache_hits")
        obj, new_discovery, failure_reason = _response_from_cache(db, user, cached)
        success = obj is not None
        if success:
            spend_stamina_for_successful_craft(user)
        _finish_plaza_use(db, plaza_use, "success" if success else "failed", obj.id if obj else None)
        if plaza_use is not None and not success:
            db.commit()
        elif success:
            db.commit()
        return {
            "success": success,
            "operation": operation,
            "result": obj,
            "failure_reason": failure_reason,
            "cached": True,
            "new_discovery": new_discovery,
            "first_discovery": False,
            "plaza_craft_remaining_today": _plaza_remaining_for_response(db, user.id, plaza_use),
        }

    ensure_can_add_discovery(db, user)
    _safe_expunge(db, a, b)
    release_connection(db)
    lock = await _get_lock(key)
    lock_wait_started = time.perf_counter()
    was_locked = lock.locked()
    async with lock:
        wait_ms = int((time.perf_counter() - lock_wait_started) * 1000)
        observe("craft.lock_wait_ms", wait_ms)
        if was_locked or wait_ms > 0:
            log_event(logging.INFO, "craft.lock_wait", operation=operation, pair=key[1:], wait_ms=wait_ms)
        cached = recipe_cache.get(key)
        if cached:
            increment("craft.cache_hits")
            user = db.get(User, user_id)
            if user is None:
                raise HTTPException(status_code=401, detail="登录状态已失效")
            obj, new_discovery, failure_reason = _response_from_cache(db, user, cached)
            success = obj is not None
            if success:
                spend_stamina_for_successful_craft(user)
            plaza_use = _reload_plaza_use(db, plaza_use)
            _finish_plaza_use(db, plaza_use, "success" if success else "failed", obj.id if obj else None)
            if success or plaza_use is not None:
                db.commit()
            return {
                "success": success,
                "operation": operation,
                "result": obj,
                "failure_reason": failure_reason,
                "cached": True,
                "new_discovery": new_discovery,
                "first_discovery": False,
                "plaza_craft_remaining_today": _plaza_remaining_for_response(db, user.id, plaza_use),
            }

        increment("craft.cache_misses")
        try:
            timed = await generate_craft_result(a, b, operation)
        except RuntimeError as exc:
            increment("craft.errors")
            log_exception_event(
                "craft.generation_failed",
                exc,
                operation=operation,
                pair=key[1:],
            )
            plaza_use = _reload_plaza_use(db, plaza_use)
            _finish_plaza_use(db, plaza_use, "error")
            if plaza_use is not None:
                db.commit()
            raise HTTPException(status_code=502, detail="合成生成暂时失败，请稍后重试") from exc
        user = db.get(User, user_id)
        if user is None:
            raise HTTPException(status_code=401, detail="登录状态已失效")
        _validate_ingredients_after_generation(db, user, key, plaza_input)
        a = db.get(GameObject, key[1])
        b = db.get(GameObject, key[2])
        if a is None or b is None:
            raise HTTPException(status_code=404, detail="对象不存在")
        ensure_object_not_banned(a, "合成")
        ensure_object_not_banned(b, "合成")
        result = timed.data
        assert isinstance(result, LLMObjectResult)
        if not result.success:
            increment("craft.failures")
            log_event(
                logging.INFO,
                "craft.logical_failure",
                operation=operation,
                pair=key[1:],
                latency_ms=timed.latency_ms,
                failure_reason=result.failure_reason,
            )
            recipe = Recipe(
                operation=operation,
                ingredient_a_id=key[1],
                ingredient_b_id=key[2],
                failed=True,
                failure_reason=result.failure_reason,
                llm_raw_response=timed.raw,
                llm_latency_ms=timed.latency_ms,
            )
            db.add(recipe)
            db.flush()
            plaza_use = _reload_plaza_use(db, plaza_use)
            _finish_plaza_use(db, plaza_use, "failed")
            db.commit()
            recipe_cache[key] = RecipeCacheValue(True, None, result.failure_reason)
            return {
                "success": False,
                "operation": operation,
                "result": None,
                "failure_reason": result.failure_reason,
                "cached": False,
                "new_discovery": False,
                "first_discovery": False,
                "plaza_craft_remaining_today": _plaza_remaining_for_response(db, user.id, plaza_use),
            }

        existing_result = db.scalar(select(GameObject).where(GameObject.name == result.name, GameObject.type == result.type))
        if existing_result is not None and existing_result.is_banned:
            increment("craft.failures")
            failure_reason = _banned_result_failure_reason(existing_result)
            log_event(
                logging.INFO,
                "craft.banned_result",
                operation=operation,
                pair=key[1:],
                result_object_id=existing_result.id,
                latency_ms=timed.latency_ms,
                failure_reason=failure_reason,
            )
            recipe = Recipe(
                operation=operation,
                ingredient_a_id=key[1],
                ingredient_b_id=key[2],
                failed=True,
                failure_reason=failure_reason,
                llm_raw_response=timed.raw,
                llm_latency_ms=timed.latency_ms,
            )
            db.add(recipe)
            db.flush()
            plaza_use = _reload_plaza_use(db, plaza_use)
            _finish_plaza_use(db, plaza_use, "failed")
            db.commit()
            recipe_cache[key] = RecipeCacheValue(True, None, failure_reason)
            return {
                "success": False,
                "operation": operation,
                "result": None,
                "failure_reason": failure_reason,
                "cached": False,
                "new_discovery": False,
                "first_discovery": False,
                "plaza_craft_remaining_today": _plaza_remaining_for_response(db, user.id, plaza_use),
            }
        obj, first_discovery = _object_from_llm(db, user, result)
        increment("craft.successes")
        new_discovery = grant_discovery(db, user, obj, "craft")
        spend_stamina_for_successful_craft(user)
        log_event(
            logging.INFO,
            "craft.success",
            operation=operation,
            pair=key[1:],
            result_object_id=obj.id,
            result_type=obj.type,
            latency_ms=timed.latency_ms,
            first_discovery=first_discovery,
            new_discovery=new_discovery,
        )
        recipe = Recipe(
            operation=operation,
            ingredient_a_id=key[1],
            ingredient_b_id=key[2],
            result_object_id=obj.id,
            failed=False,
            llm_raw_response=timed.raw,
            llm_latency_ms=timed.latency_ms,
        )
        db.add(recipe)
        db.flush()
        plaza_use = _reload_plaza_use(db, plaza_use)
        _finish_plaza_use(db, plaza_use, "success", obj.id)
        db.commit()
        recipe_cache[key] = RecipeCacheValue(False, obj.id, None)
        return {
            "success": True,
            "operation": operation,
            "result": obj,
            "failure_reason": None,
            "cached": False,
            "new_discovery": new_discovery,
            "first_discovery": first_discovery,
            "plaza_craft_remaining_today": _plaza_remaining_for_response(db, user.id, plaza_use),
        }
