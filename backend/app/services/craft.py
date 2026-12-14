from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from threading import Lock, RLock
from types import SimpleNamespace
from typing import Literal

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import release_connection
from ..models import GameObject, ObjectCategoryAssignment, PlazaCraftUse, Recipe, User
from .bitmap import has_object
from .bounties import consume_bounty_temp_material, get_valid_bounty_temp_material
from .llm import LLMObjectResult, generate_craft_result, llm_failure_public_message
from .language import to_simplified_text
from .metrics import increment, observe
from .object_bans import ensure_object_not_banned
from .object_catalog import ObjectCatalogFull, create_game_object
from .economy import settle_stamina, spend_stamina_for_successful_craft
from .easter_eggs import EASTER_EGG_SOURCE, EASTER_EGG_UNOPENED_REASON
from .player_objects import ensure_can_add_discovery, grant_discovery
from .plaza import (
    PLAZA_WRITE_RATE_LIMIT_PER_MINUTE,
    ensure_plaza_craft_available,
    get_valid_plaza_display,
    plaza_remaining_today,
)
from .rate_limit import check_player_rate_limit
from .runtime_logging import log_event

CraftOperation = Literal["add", "subtract"]
RecipeCacheKey = tuple[str, int, int]
CRAFT_GENERATION_TIMEOUT_SECONDS = 65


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


@dataclass(frozen=True)
class BountyTempIngredientInput:
    owned_object_id: int
    temp_object_id: int
    temp_material_id: int


recipe_cache: dict[RecipeCacheKey, RecipeCacheValue] = {}
_recipe_cache_lock = RLock()
_recipe_cache_reload_lock = Lock()
_recipe_cache_reload_pending: dict[RecipeCacheKey, RecipeCacheValue] | None = None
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
    global _recipe_cache_reload_pending

    with _recipe_cache_reload_lock:
        with _recipe_cache_lock:
            _recipe_cache_reload_pending = {}
        try:
            loaded: dict[RecipeCacheKey, RecipeCacheValue] = {}
            for recipe in db.scalars(select(Recipe)).all():
                operation = recipe.operation if recipe.operation in {"add", "subtract"} else "add"
                key = recipe_cache_key(operation, recipe.ingredient_a_id, recipe.ingredient_b_id)  # type: ignore[arg-type]
                loaded[key] = RecipeCacheValue(
                    failed=recipe.failed,
                    result_object_id=recipe.result_object_id,
                    failure_reason=to_simplified_text(recipe.failure_reason),
                )
        except Exception:
            with _recipe_cache_lock:
                _recipe_cache_reload_pending = None
            raise
        with _recipe_cache_lock:
            loaded.update(_recipe_cache_reload_pending or {})
            recipe_cache.clear()
            recipe_cache.update(loaded)
            _recipe_cache_reload_pending = None


def get_recipe_cache_value(key: RecipeCacheKey) -> RecipeCacheValue | None:
    with _recipe_cache_lock:
        return recipe_cache.get(key)


def set_recipe_cache_value(key: RecipeCacheKey, value: RecipeCacheValue) -> None:
    with _recipe_cache_lock:
        recipe_cache[key] = value
        if _recipe_cache_reload_pending is not None:
            _recipe_cache_reload_pending[key] = value


def recipe_cache_snapshot() -> dict[RecipeCacheKey, RecipeCacheValue]:
    with _recipe_cache_lock:
        return dict(recipe_cache)


def _rehydrate_recipe_cache_value(db: Session, key: RecipeCacheKey) -> RecipeCacheValue | None:
    recipe = db.scalar(
        select(Recipe).where(
            Recipe.operation == key[0],
            Recipe.ingredient_a_id == key[1],
            Recipe.ingredient_b_id == key[2],
        )
    )
    if recipe is None:
        return None
    value = RecipeCacheValue(
        failed=recipe.failed,
        result_object_id=recipe.result_object_id,
        failure_reason=to_simplified_text(recipe.failure_reason),
    )
    set_recipe_cache_value(key, value)
    return value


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


def _llm_object_snapshot(obj: GameObject) -> GameObject:
    return SimpleNamespace(
        id=obj.id,
        name=obj.name,
        emoji=obj.emoji,
        type=obj.type,
        description=obj.description,
        background=obj.background,
    )  # type: ignore[return-value]


def _object_from_llm(db: Session, user: User, result: LLMObjectResult) -> tuple[GameObject, bool]:
    existing = db.scalar(select(GameObject).where(GameObject.name == result.name, GameObject.type == result.type))
    if existing:
        if existing.source == EASTER_EGG_SOURCE:
            raise HTTPException(status_code=400, detail=EASTER_EGG_UNOPENED_REASON)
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
            source="llm",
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


def _response_from_cache(
    db: Session,
    user: User,
    cache_value: RecipeCacheValue,
    discovery_method: str = "recipe_cache",
) -> tuple[GameObject | None, bool, str | None]:
    if cache_value.failed or cache_value.result_object_id is None:
        return None, False, cache_value.failure_reason
    obj = db.get(GameObject, cache_value.result_object_id)
    if not obj:
        raise HTTPException(status_code=500, detail="合成缓存指向的对象不存在")
    if obj.is_banned:
        return None, False, _banned_result_failure_reason(obj)
    new_discovery = grant_discovery(db, user, obj, discovery_method)
    return obj, new_discovery, None


def _shared_category_ids_for_ingredients(db: Session, user_id: int, left_id: int, right_id: int) -> list[int]:
    rows = db.execute(
        select(ObjectCategoryAssignment.object_id, ObjectCategoryAssignment.category_id).where(
            ObjectCategoryAssignment.user_id == user_id,
            ObjectCategoryAssignment.object_id.in_([left_id, right_id]),
        )
    ).all()
    categories_by_object: dict[int, set[int]] = {left_id: set(), right_id: set()}
    for object_id, category_id in rows:
        categories_by_object.setdefault(object_id, set()).add(category_id)
    shared = categories_by_object.get(left_id, set()) & categories_by_object.get(right_id, set())
    return sorted(shared)


def _craft_category_inheritance_enabled(user: User) -> bool:
    return bool(getattr(user, "craft_category_inheritance_enabled", True))


def _shared_category_ids_for_user(db: Session, user: User, left_id: int, right_id: int) -> list[int]:
    if not _craft_category_inheritance_enabled(user):
        return []
    return _shared_category_ids_for_ingredients(db, user.id, left_id, right_id)


def _inherit_shared_categories(db: Session, user_id: int, result_object_id: int, category_ids: list[int]) -> list[int]:
    if not category_ids:
        return []
    existing_ids = set(
        db.scalars(
            select(ObjectCategoryAssignment.category_id).where(
                ObjectCategoryAssignment.user_id == user_id,
                ObjectCategoryAssignment.object_id == result_object_id,
                ObjectCategoryAssignment.category_id.in_(category_ids),
            )
        ).all()
    )
    inherited: list[int] = []
    for category_id in category_ids:
        if category_id in existing_ids:
            continue
        db.add(ObjectCategoryAssignment(user_id=user_id, object_id=result_object_id, category_id=category_id))
        inherited.append(category_id)
    if inherited:
        db.flush()
    return inherited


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


def _cancel_plaza_use_for_llm_error(db: Session, record: PlazaCraftUse | None) -> None:
    """Keep the failed provider attempt auditable without charging a use."""
    if record is None:
        return
    record.result_status = "llm_error"
    record.result_object_id = None
    db.flush()


def _reload_plaza_use(db: Session, record: PlazaCraftUse | None) -> PlazaCraftUse | None:
    if record is None:
        return None
    return db.get(PlazaCraftUse, record.id)


def _plaza_remaining_for_response(db: Session, user_id: int, record: PlazaCraftUse | None) -> int | None:
    return plaza_remaining_today(db, user_id) if record is not None else None


def _has_easter_egg_ingredient(a: GameObject, b: GameObject) -> bool:
    return a.source == EASTER_EGG_SOURCE or b.source == EASTER_EGG_SOURCE


def _get_ingredients(
    db: Session,
    user: User,
    key: RecipeCacheKey,
    plaza_input: PlazaIngredientInput | None,
    bounty_temp_input: BountyTempIngredientInput | None,
) -> tuple[GameObject, GameObject]:
    if plaza_input is not None and bounty_temp_input is not None:
        raise HTTPException(status_code=400, detail="一次合成只能使用 1 个特殊材料")
    if plaza_input is None and bounty_temp_input is None:
        return _get_discovered_object(db, user, key[1]), _get_discovered_object(db, user, key[2])
    if plaza_input is not None:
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
    assert bounty_temp_input is not None
    owned_id = bounty_temp_input.owned_object_id
    temp_id = bounty_temp_input.temp_object_id
    if key[1] == owned_id and key[2] == temp_id:
        owned = _get_discovered_object(db, user, owned_id)
        _material, temp_obj = get_valid_bounty_temp_material(db, user, bounty_temp_input.temp_material_id, temp_id)
        return owned, temp_obj
    if key[1] == temp_id and key[2] == owned_id:
        _material, temp_obj = get_valid_bounty_temp_material(db, user, bounty_temp_input.temp_material_id, temp_id)
        owned = _get_discovered_object(db, user, owned_id)
        return temp_obj, owned
    raise HTTPException(status_code=400, detail="临时悬赏材料无效")


def _validate_ingredients_after_generation(
    db: Session,
    user: User,
    key: RecipeCacheKey,
    plaza_input: PlazaIngredientInput | None,
    bounty_temp_input: BountyTempIngredientInput | None,
) -> None:
    if plaza_input is None and bounty_temp_input is None:
        if not has_object(db, user.id, key[1]) or not has_object(db, user.id, key[2]):
            raise HTTPException(status_code=403, detail="对象尚未被该玩家发现")
        return
    if plaza_input is not None:
        if not has_object(db, user.id, plaza_input.owned_object_id):
            raise HTTPException(status_code=403, detail="对象尚未被该玩家发现")
        return
    assert bounty_temp_input is not None
    if not has_object(db, user.id, bounty_temp_input.owned_object_id):
        raise HTTPException(status_code=403, detail="对象尚未被该玩家发现")
    get_valid_bounty_temp_material(db, user, bounty_temp_input.temp_material_id, bounty_temp_input.temp_object_id)


def _consume_bounty_temp_on_success(
    db: Session,
    user: User,
    bounty_temp_input: BountyTempIngredientInput | None,
    operation: CraftOperation,
    result_object_id: int | None,
) -> None:
    if bounty_temp_input is None:
        return
    consume_bounty_temp_material(db, user, bounty_temp_input.temp_material_id, operation, result_object_id)


async def craft_objects(
    db: Session,
    user: User,
    ingredient_ids: list[int],
    operation: CraftOperation = "add",
    plaza_input: PlazaIngredientInput | None = None,
    bounty_temp_input: BountyTempIngredientInput | None = None,
    discovery_method: str = "craft",
    cached_discovery_method: str = "recipe_cache",
) -> dict:
    user_id = user.id
    settle_stamina(user)
    if operation not in {"add", "subtract"}:
        raise HTTPException(status_code=400, detail="合成操作无效")
    if plaza_input is not None and bounty_temp_input is not None:
        raise HTTPException(status_code=400, detail="一次合成只能使用 1 个特殊材料")
    plaza_use = _record_plaza_use(db, user, plaza_input, operation)
    key = recipe_cache_key(operation, ingredient_ids[0], ingredient_ids[1])
    a, b = _get_ingredients(db, user, key, plaza_input, bounty_temp_input)
    ensure_object_not_banned(a, "合成")
    ensure_object_not_banned(b, "合成")
    shared_category_ids = _shared_category_ids_for_user(db, user, key[1], key[2])

    cached = get_recipe_cache_value(key)
    if cached:
        increment("craft.cache_hits")
        obj, new_discovery, failure_reason = _response_from_cache(db, user, cached, cached_discovery_method)
        success = obj is not None
        if success:
            _inherit_shared_categories(db, user.id, obj.id, shared_category_ids)
            spend_stamina_for_successful_craft(user)
            _consume_bounty_temp_on_success(db, user, bounty_temp_input, operation, obj.id)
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

    if _has_easter_egg_ingredient(a, b):
        lock = await _get_lock(key)
        async with lock:
            cached = get_recipe_cache_value(key)
            if cached is None:
                cached = _rehydrate_recipe_cache_value(db, key)
                if cached is not None:
                    increment("craft.cache_db_hits")
                    log_event(
                        logging.INFO,
                        "craft.cache_rehydrated",
                        operation=operation,
                        pair=key[1:],
                        failed=cached.failed,
                        result_object_id=cached.result_object_id,
                    )
            if cached:
                increment("craft.cache_hits")
                obj, new_discovery, failure_reason = _response_from_cache(db, user, cached, cached_discovery_method)
                success = obj is not None
                if success:
                    _inherit_shared_categories(db, user.id, obj.id, shared_category_ids)
                    spend_stamina_for_successful_craft(user)
                    _consume_bounty_temp_on_success(db, user, bounty_temp_input, operation, obj.id)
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
            recipe = Recipe(
                operation=operation,
                ingredient_a_id=key[1],
                ingredient_b_id=key[2],
                failed=True,
                failure_reason=EASTER_EGG_UNOPENED_REASON,
            )
            db.add(recipe)
            db.flush()
            _finish_plaza_use(db, plaza_use, "failed")
            db.commit()
            set_recipe_cache_value(key, RecipeCacheValue(True, None, EASTER_EGG_UNOPENED_REASON))
            increment("craft.failures")
            log_event(
                logging.INFO,
                "craft.easter_egg_unopened",
                operation=operation,
                pair=key[1:],
                failure_reason=EASTER_EGG_UNOPENED_REASON,
            )
            return {
                "success": False,
                "operation": operation,
                "result": None,
                "failure_reason": EASTER_EGG_UNOPENED_REASON,
                "cached": False,
                "new_discovery": False,
                "first_discovery": False,
                "plaza_craft_remaining_today": _plaza_remaining_for_response(db, user.id, plaza_use),
            }

    ensure_can_add_discovery(db, user)
    llm_a = _llm_object_snapshot(a)
    llm_b = _llm_object_snapshot(b)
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
        cached = get_recipe_cache_value(key)
        if cached is None:
            cached = _rehydrate_recipe_cache_value(db, key)
            if cached is not None:
                increment("craft.cache_db_hits")
                log_event(
                    logging.INFO,
                    "craft.cache_rehydrated",
                    operation=operation,
                    pair=key[1:],
                    failed=cached.failed,
                    result_object_id=cached.result_object_id,
                )
        if cached:
            increment("craft.cache_hits")
            user = db.get(User, user_id)
            if user is None:
                raise HTTPException(status_code=401, detail="登录状态已失效")
            shared_category_ids = _shared_category_ids_for_user(db, user, key[1], key[2])
            obj, new_discovery, failure_reason = _response_from_cache(db, user, cached, cached_discovery_method)
            success = obj is not None
            if success:
                _inherit_shared_categories(db, user.id, obj.id, shared_category_ids)
                spend_stamina_for_successful_craft(user)
                _consume_bounty_temp_on_success(db, user, bounty_temp_input, operation, obj.id)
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

        release_connection(db, commit=False)
        increment("craft.cache_misses")
        try:
            async with asyncio.timeout(CRAFT_GENERATION_TIMEOUT_SECONDS):
                timed = await generate_craft_result(
                    llm_a,
                    llm_b,
                    operation,
                    user_id=user_id,
                    source="player",
                    context={"pair": list(key[1:]), "plaza": plaza_input is not None},
                )
        except TimeoutError as exc:
            increment("craft.errors")
            log_event(
                logging.WARNING,
                "craft.generation_timeout",
                operation=operation,
                pair=key[1:],
                timeout_seconds=CRAFT_GENERATION_TIMEOUT_SECONDS,
            )
            plaza_use = _reload_plaza_use(db, plaza_use)
            _cancel_plaza_use_for_llm_error(db, plaza_use)
            if plaza_use is not None:
                db.commit()
            raise HTTPException(
                status_code=504,
                detail="AI调用超时，本次不扣费，请稍后再试",
            ) from exc
        except RuntimeError as exc:
            increment("craft.errors")
            log_event(
                logging.ERROR,
                "craft.generation_failed",
                operation=operation,
                pair=key[1:],
                error_type=type(exc).__name__,
                failure_reason=str(exc),
            )
            plaza_use = _reload_plaza_use(db, plaza_use)
            _cancel_plaza_use_for_llm_error(db, plaza_use)
            if plaza_use is not None:
                db.commit()
            raise HTTPException(
                status_code=502,
                detail=llm_failure_public_message(exc, "合成生成暂时失败，请稍后重试"),
            ) from exc
        user = db.get(User, user_id)
        if user is None:
            raise HTTPException(status_code=401, detail="登录状态已失效")
        _validate_ingredients_after_generation(db, user, key, plaza_input, bounty_temp_input)
        shared_category_ids = _shared_category_ids_for_user(db, user, key[1], key[2])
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
            set_recipe_cache_value(key, RecipeCacheValue(True, None, result.failure_reason))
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
            set_recipe_cache_value(key, RecipeCacheValue(True, None, failure_reason))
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
        if existing_result is not None and existing_result.source == EASTER_EGG_SOURCE:
            increment("craft.failures")
            log_event(
                logging.INFO,
                "craft.easter_egg_result_blocked",
                operation=operation,
                pair=key[1:],
                result_object_id=existing_result.id,
                latency_ms=timed.latency_ms,
                failure_reason=EASTER_EGG_UNOPENED_REASON,
            )
            recipe = Recipe(
                operation=operation,
                ingredient_a_id=key[1],
                ingredient_b_id=key[2],
                failed=True,
                failure_reason=EASTER_EGG_UNOPENED_REASON,
                llm_raw_response=timed.raw,
                llm_latency_ms=timed.latency_ms,
            )
            db.add(recipe)
            db.flush()
            plaza_use = _reload_plaza_use(db, plaza_use)
            _finish_plaza_use(db, plaza_use, "failed")
            db.commit()
            set_recipe_cache_value(key, RecipeCacheValue(True, None, EASTER_EGG_UNOPENED_REASON))
            return {
                "success": False,
                "operation": operation,
                "result": None,
                "failure_reason": EASTER_EGG_UNOPENED_REASON,
                "cached": False,
                "new_discovery": False,
                "first_discovery": False,
                "plaza_craft_remaining_today": _plaza_remaining_for_response(db, user.id, plaza_use),
            }
        obj, first_discovery = _object_from_llm(db, user, result)
        increment("craft.successes")
        new_discovery = grant_discovery(db, user, obj, discovery_method)
        inherited_category_ids = _inherit_shared_categories(db, user.id, obj.id, shared_category_ids)
        spend_stamina_for_successful_craft(user)
        _consume_bounty_temp_on_success(db, user, bounty_temp_input, operation, obj.id)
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
            inherited_category_ids=inherited_category_ids,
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
        set_recipe_cache_value(key, RecipeCacheValue(False, obj.id, None))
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
