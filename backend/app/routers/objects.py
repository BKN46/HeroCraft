from __future__ import annotations

import json
import re
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased

from ..db import get_db, release_connection
from ..models import GameObject, ObjectCategory, ObjectCategoryAssignment, PlayerBitmap, PlayerDiscovery, PlayerObjectPreference, Recipe, User
from ..schemas import (
    AutoObjectCategoryRequest,
    AutoObjectCategoryResponse,
    CraftSourceOut,
    GameObjectOut,
    ObjectCategoryAssignmentRequest,
    ObjectCategoryOut,
    ObjectPreferenceOut,
    ObjectPreferencePayload,
    ObjectGroupPreference,
    ObjectCategoryWriteRequest,
    ObjectDestroyResponse,
    ObjectDetailOut,
    ObjectListResponse,
    ObjectType,
    SyncPullResponse,
)
from ..security import get_current_user
from ..services.bitmap import discovered_ids_from_bitmap, has_object
from ..services.battle import reset_daily_counters
from ..services.object_auto_category import auto_classify_objects
from ..services.player_objects import destroy_player_object, object_storage_limit

router = APIRouter(tags=["objects"])
SYNC_DAILY_LIMIT = 2
FIXED_CATEGORY_TAB_IDS = {"all", "first_craft", "none"}
CATEGORY_TAB_PATTERN = re.compile(r"^category:(\d+)$")


def object_out(
    obj: GameObject,
    discovered_at: datetime | None = None,
    discovery_method: str | None = None,
    viewer_user_id: int | None = None,
    category_ids: list[int] | None = None,
) -> GameObjectOut:
    return GameObjectOut(
        id=obj.id,
        name=obj.name,
        emoji=obj.emoji,
        type=obj.type,  # type: ignore[arg-type]
        description=obj.description,
        character_summary=obj.character_summary,
        background=obj.background,
        specialty=obj.specialty,
        weakness=obj.weakness,
        source=obj.source if obj.source in {"system", "llm", "easter_egg"} else "llm",
        is_banned=obj.is_banned,
        ban_reason=obj.ban_reason,
        banned_at=obj.banned_at,
        banned_by_user_id=obj.banned_by_user_id,
        first_discoverer_id=obj.first_discoverer_id,
        first_discoverer_nickname=obj.first_discoverer_nickname,
        created_at=obj.created_at,
        discovered_at=discovered_at,
        discovery_method=discovery_method,
        is_first_discoverer=viewer_user_id is not None and obj.first_discoverer_id == viewer_user_id,
        category_ids=category_ids or [],
    )


def category_out(category: ObjectCategory) -> ObjectCategoryOut:
    return ObjectCategoryOut(
        id=category.id,
        name=category.name,
        created_at=category.created_at,
        updated_at=category.updated_at,
    )


def object_category_ids(db: Session, user_id: int, object_id: int) -> list[int]:
    return list(
        db.scalars(
            select(ObjectCategoryAssignment.category_id)
            .where(
                ObjectCategoryAssignment.user_id == user_id,
                ObjectCategoryAssignment.object_id == object_id,
            )
            .order_by(ObjectCategoryAssignment.category_id.asc())
        ).all()
    )


def object_category_map(db: Session, user_id: int, object_ids: list[int]) -> dict[int, list[int]]:
    if not object_ids:
        return {}
    rows = db.execute(
        select(ObjectCategoryAssignment.object_id, ObjectCategoryAssignment.category_id)
        .where(
            ObjectCategoryAssignment.user_id == user_id,
            ObjectCategoryAssignment.object_id.in_(object_ids),
        )
        .order_by(ObjectCategoryAssignment.category_id.asc())
    ).all()
    result: dict[int, list[int]] = {object_id: [] for object_id in object_ids}
    for object_id, category_id in rows:
        result.setdefault(object_id, []).append(category_id)
    return result


def object_detail_out(db: Session, user: User, obj: GameObject) -> ObjectDetailOut:
    ingredient_a = aliased(GameObject)
    ingredient_b = aliased(GameObject)
    discovered_ids = select(PlayerDiscovery.object_id).where(PlayerDiscovery.user_id == user.id)
    discovery = db.execute(
        select(PlayerDiscovery.discovered_at, PlayerDiscovery.method).where(
            PlayerDiscovery.user_id == user.id,
            PlayerDiscovery.object_id == obj.id,
        )
    ).one_or_none()
    rows = db.execute(
        select(Recipe, ingredient_a, ingredient_b)
        .join(ingredient_a, ingredient_a.id == Recipe.ingredient_a_id)
        .join(ingredient_b, ingredient_b.id == Recipe.ingredient_b_id)
        .where(
            Recipe.failed.is_(False),
            Recipe.result_object_id == obj.id,
            Recipe.ingredient_a_id.in_(discovered_ids),
            Recipe.ingredient_b_id.in_(discovered_ids),
        )
        .order_by(Recipe.id)
    ).all()
    return ObjectDetailOut(
        **object_out(
            obj,
            discovered_at=discovery[0] if discovery else None,
            discovery_method=discovery[1] if discovery else None,
            viewer_user_id=user.id,
            category_ids=object_category_ids(db, user.id, obj.id),
        ).model_dump(),
        craft_sources=[
            CraftSourceOut(
                operation=recipe.operation,  # type: ignore[arg-type]
                ingredient_a=object_out(ingredient_a_obj),
                ingredient_b=object_out(ingredient_b_obj),
            )
            for recipe, ingredient_a_obj, ingredient_b_obj in rows
        ],
    )


@router.get("/objects/mine", response_model=ObjectListResponse)
def my_objects(
    object_type: ObjectType | None = Query(default=None, alias="type"),
    q: str | None = None,
    limit: int = Query(default=200, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ObjectListResponse:
    query = select(GameObject, PlayerDiscovery.discovered_at, PlayerDiscovery.method).join(
        PlayerDiscovery, PlayerDiscovery.object_id == GameObject.id
    ).where(
        PlayerDiscovery.user_id == user.id
    )
    count_query = select(func.count(GameObject.id)).join(PlayerDiscovery, PlayerDiscovery.object_id == GameObject.id).where(
        PlayerDiscovery.user_id == user.id
    )
    if object_type:
        query = query.where(GameObject.type == object_type)
        count_query = count_query.where(GameObject.type == object_type)
    if q:
        like = f"%{q.strip()}%"
        query = query.where(GameObject.name.like(like))
        count_query = count_query.where(GameObject.name.like(like))
    total = db.scalar(count_query) or 0
    rows = db.execute(
        query.order_by(PlayerDiscovery.discovered_at.asc(), PlayerDiscovery.id.asc()).offset(offset).limit(limit)
    ).all()
    category_ids_by_object = object_category_map(db, user.id, [item.id for item, _discovered_at, _method in rows])
    response = ObjectListResponse(
        items=[
            object_out(
                item,
                discovered_at=discovered_at,
                discovery_method=method,
                viewer_user_id=user.id,
                category_ids=category_ids_by_object.get(item.id, []),
            )
            for item, discovered_at, method in rows
        ],
        total=total,
        limit=limit,
        offset=offset,
    )
    release_connection(db, commit=False)
    return response


def _dedupe_json_list(value: str, expected_type: type) -> list:
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        return []
    if not isinstance(parsed, list):
        return []
    seen = set()
    result = []
    for item in parsed:
        if not isinstance(item, expected_type) or isinstance(item, bool) or item in seen:
            continue
        seen.add(item)
        result.append(item)
    return result


def _object_group_json_list(value: str) -> list[ObjectGroupPreference]:
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        return []
    if not isinstance(parsed, list):
        return []
    groups: list[ObjectGroupPreference] = []
    for item in parsed:
        if not isinstance(item, dict):
            continue
        try:
            groups.append(ObjectGroupPreference.model_validate(item))
        except ValueError:
            continue
    return groups


def _clean_category_tab_order(db: Session, user_id: int, tab_ids: list[str]) -> list[str]:
    category_ids = set(db.scalars(select(ObjectCategory.id).where(ObjectCategory.user_id == user_id)).all())
    seen: set[str] = set()
    cleaned: list[str] = []
    for tab_id in tab_ids:
        normalized_tab_id = tab_id
        if tab_id in FIXED_CATEGORY_TAB_IDS:
            valid = True
        else:
            match = CATEGORY_TAB_PATTERN.match(tab_id)
            category_id = int(match.group(1)) if match else 0
            valid = category_id in category_ids
            normalized_tab_id = f"category:{category_id}" if valid else tab_id
        if valid and normalized_tab_id not in seen:
            seen.add(normalized_tab_id)
            cleaned.append(normalized_tab_id)
    return cleaned


def _discovered_id_set(db: Session, user_id: int, object_ids: list[int]) -> set[int]:
    if not object_ids:
        return set()
    return set(
        db.scalars(
            select(PlayerDiscovery.object_id).where(
                PlayerDiscovery.user_id == user_id,
                PlayerDiscovery.object_id.in_(object_ids),
            )
        ).all()
    )


def _clean_object_order(db: Session, user_id: int, object_ids: list[int]) -> list[int]:
    if not object_ids:
        return []
    discovered_ids = _discovered_id_set(db, user_id, object_ids)
    seen: set[int] = set()
    cleaned: list[int] = []
    for object_id in object_ids:
        if object_id in discovered_ids and object_id not in seen:
            seen.add(object_id)
            cleaned.append(object_id)
    return cleaned


def _clean_object_groups(
    db: Session,
    user_id: int,
    groups: list[ObjectGroupPreference],
) -> list[ObjectGroupPreference]:
    object_ids = [object_id for group in groups for object_id in group.object_ids]
    discovered_ids = _discovered_id_set(db, user_id, object_ids)
    seen_group_ids: set[str] = set()
    assigned_object_ids: set[int] = set()
    cleaned: list[ObjectGroupPreference] = []
    for group in groups:
        group_id = group.id.strip()
        if not group_id or group_id in seen_group_ids:
            continue
        next_ids: list[int] = []
        for object_id in group.object_ids:
            if object_id not in discovered_ids or object_id in assigned_object_ids:
                continue
            next_ids.append(object_id)
        if len(next_ids) < 2:
            continue
        assigned_object_ids.update(next_ids)
        seen_group_ids.add(group_id)
        cleaned.append(ObjectGroupPreference(id=group_id, object_ids=next_ids))
    return cleaned


def _preference_out(db: Session, user_id: int, preference: PlayerObjectPreference | None) -> ObjectPreferenceOut:
    if preference is None:
        return ObjectPreferenceOut(category_tab_order=[], object_order=[], object_groups=[], updated_at=None)
    return ObjectPreferenceOut(
        category_tab_order=_clean_category_tab_order(
            db,
            user_id,
            _dedupe_json_list(preference.category_tab_order_json, str),
        ),
        object_order=_clean_object_order(db, user_id, _dedupe_json_list(preference.object_order_json, int)),
        object_groups=_clean_object_groups(
            db,
            user_id,
            _object_group_json_list(getattr(preference, "object_groups_json", "[]")),
        ),
        updated_at=preference.updated_at,
    )


@router.get("/object-preferences", response_model=ObjectPreferenceOut)
def get_object_preferences(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ObjectPreferenceOut:
    preference = db.get(PlayerObjectPreference, user.id)
    response = _preference_out(db, user.id, preference)
    release_connection(db, commit=False)
    return response


@router.put("/object-preferences", response_model=ObjectPreferenceOut)
def put_object_preferences(
    payload: ObjectPreferencePayload,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ObjectPreferenceOut:
    category_tab_order = _clean_category_tab_order(db, user.id, payload.category_tab_order)
    object_order = _clean_object_order(db, user.id, payload.object_order)
    object_groups = _clean_object_groups(db, user.id, payload.object_groups)
    preference = db.get(PlayerObjectPreference, user.id)
    if preference is None:
        preference = PlayerObjectPreference(user_id=user.id)
        db.add(preference)
    preference.category_tab_order_json = json.dumps(category_tab_order, ensure_ascii=False)
    preference.object_order_json = json.dumps(object_order, ensure_ascii=False)
    preference.object_groups_json = json.dumps([group.model_dump() for group in object_groups], ensure_ascii=False)
    db.commit()
    db.refresh(preference)
    return _preference_out(db, user.id, preference)


@router.get("/object-categories", response_model=list[ObjectCategoryOut])
def list_object_categories(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ObjectCategoryOut]:
    categories = db.scalars(
        select(ObjectCategory).where(ObjectCategory.user_id == user.id).order_by(ObjectCategory.name.asc(), ObjectCategory.id.asc())
    ).all()
    response = [category_out(category) for category in categories]
    release_connection(db, commit=False)
    return response


@router.post("/object-categories", response_model=ObjectCategoryOut)
def create_object_category(
    payload: ObjectCategoryWriteRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ObjectCategoryOut:
    category = ObjectCategory(user_id=user.id, name=payload.name)
    db.add(category)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="分类名称已存在")
    db.refresh(category)
    return category_out(category)


@router.post("/object-categories/auto-classify", response_model=AutoObjectCategoryResponse)
async def auto_classify_object_category(
    payload: AutoObjectCategoryRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AutoObjectCategoryResponse:
    result = await auto_classify_objects(db, user, payload.name, payload.requirement)
    return AutoObjectCategoryResponse(
        category=category_out(result["category"]),
        cost_diamonds=result["cost_diamonds"],
        diamonds=result["diamonds"],
        evaluated_count=result["evaluated_count"],
        matched_count=result["matched_count"],
        assigned_count=result["assigned_count"],
        matched_object_ids=result["matched_object_ids"],
    )


@router.patch("/object-categories/{category_id}", response_model=ObjectCategoryOut)
def rename_object_category(
    category_id: int,
    payload: ObjectCategoryWriteRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ObjectCategoryOut:
    category = db.scalar(select(ObjectCategory).where(ObjectCategory.id == category_id, ObjectCategory.user_id == user.id))
    if category is None:
        raise HTTPException(status_code=404, detail="分类不存在")
    category.name = payload.name
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="分类名称已存在")
    db.refresh(category)
    return category_out(category)


@router.delete("/object-categories/{category_id}")
def delete_object_category(
    category_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, bool]:
    category = db.scalar(select(ObjectCategory).where(ObjectCategory.id == category_id, ObjectCategory.user_id == user.id))
    if category is None:
        raise HTTPException(status_code=404, detail="分类不存在")
    db.execute(delete(ObjectCategoryAssignment).where(ObjectCategoryAssignment.category_id == category_id))
    db.delete(category)
    db.commit()
    return {"ok": True}


@router.get("/objects/{object_id}", response_model=ObjectDetailOut)
def object_detail(
    object_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ObjectDetailOut:
    if not has_object(db, user.id, object_id):
        raise HTTPException(status_code=403, detail="对象尚未被该玩家发现")
    obj = db.get(GameObject, object_id)
    if not obj:
        raise HTTPException(status_code=404, detail="对象不存在")
    response = object_detail_out(db, user, obj)
    release_connection(db, commit=False)
    return response


@router.put("/objects/{object_id}/categories", response_model=GameObjectOut)
def update_object_categories(
    object_id: int,
    payload: ObjectCategoryAssignmentRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> GameObjectOut:
    discovery = db.scalar(
        select(PlayerDiscovery).where(
            PlayerDiscovery.user_id == user.id,
            PlayerDiscovery.object_id == object_id,
        )
    )
    if discovery is None or not has_object(db, user.id, object_id):
        raise HTTPException(status_code=403, detail="对象尚未被该玩家发现")
    obj = db.get(GameObject, object_id)
    if obj is None:
        raise HTTPException(status_code=404, detail="对象不存在")
    category_ids = list(dict.fromkeys(payload.category_ids))
    if category_ids:
        owned_count = db.scalar(
            select(func.count(ObjectCategory.id)).where(
                ObjectCategory.user_id == user.id,
                ObjectCategory.id.in_(category_ids),
            )
        ) or 0
        if owned_count != len(category_ids):
            raise HTTPException(status_code=400, detail="分类不存在")
    current_assignments = db.scalars(
        select(ObjectCategoryAssignment).where(
            ObjectCategoryAssignment.user_id == user.id,
            ObjectCategoryAssignment.object_id == object_id,
        )
    ).all()
    current_ids = {assignment.category_id for assignment in current_assignments}
    next_ids = set(category_ids)
    for assignment in current_assignments:
        if assignment.category_id not in next_ids:
            db.delete(assignment)
    for category_id in category_ids:
        if category_id not in current_ids:
            db.add(ObjectCategoryAssignment(user_id=user.id, object_id=object_id, category_id=category_id))
    db.commit()
    return object_out(
        obj,
        discovered_at=discovery.discovered_at,
        discovery_method=discovery.method,
        viewer_user_id=user.id,
        category_ids=category_ids,
    )


@router.delete("/objects/{object_id}", response_model=ObjectDestroyResponse)
def destroy_object(
    object_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ObjectDestroyResponse:
    storage_count, _changed_loadouts = destroy_player_object(db, user, object_id)
    db.commit()
    return ObjectDestroyResponse(
        ok=True,
        destroyed_object_id=object_id,
        wish_points=int(getattr(user, "wish_points", 0) or 0),
        object_storage_count=storage_count,
        object_storage_limit=object_storage_limit(user),
    )


@router.get("/sync/pull", response_model=SyncPullResponse)
def sync_pull(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=100, ge=1, le=500),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SyncPullResponse:
    reset_daily_counters(user)
    if user.sync_count >= SYNC_DAILY_LIMIT and page == 1:
        raise HTTPException(status_code=429, detail="今日手动同步次数已达上限")
    bitmap = db.get(PlayerBitmap, user.id)
    ids = discovered_ids_from_bitmap(bitmap.bits if bitmap else b"")
    total = db.scalar(select(func.count(PlayerDiscovery.id)).where(PlayerDiscovery.user_id == user.id)) or len(ids)
    start = (page - 1) * page_size
    rows = db.execute(
        select(GameObject, PlayerDiscovery.discovered_at, PlayerDiscovery.method)
        .join(PlayerDiscovery, PlayerDiscovery.object_id == GameObject.id)
        .where(PlayerDiscovery.user_id == user.id, GameObject.id.in_(ids))
        .order_by(PlayerDiscovery.discovered_at.asc(), PlayerDiscovery.id.asc())
        .offset(start)
        .limit(page_size)
    ).all()
    category_ids_by_object = object_category_map(db, user.id, [item.id for item, _discovered_at, _method in rows])
    if page == 1:
        user.sync_count += 1
    db.commit()
    return SyncPullResponse(
        items=[
            object_out(
                item,
                discovered_at=discovered_at,
                discovery_method=method,
                viewer_user_id=user.id,
                category_ids=category_ids_by_object.get(item.id, []),
            )
            for item, discovered_at, method in rows
        ],
        page=page,
        page_size=page_size,
        total=total,
        sync_count_today=user.sync_count,
    )
