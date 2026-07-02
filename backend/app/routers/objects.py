from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased

from ..db import get_db
from ..models import GameObject, ObjectCategory, ObjectCategoryAssignment, PlayerBitmap, PlayerDiscovery, Recipe, User
from ..schemas import (
    CraftSourceOut,
    GameObjectOut,
    ObjectCategoryAssignmentRequest,
    ObjectCategoryOut,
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
from ..services.player_objects import PLAYER_OBJECT_STORAGE_LIMIT, destroy_player_object

router = APIRouter(tags=["objects"])
SYNC_DAILY_LIMIT = 2


def object_out(
    obj: GameObject,
    discovered_at: datetime | None = None,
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
        is_banned=obj.is_banned,
        ban_reason=obj.ban_reason,
        banned_at=obj.banned_at,
        banned_by_user_id=obj.banned_by_user_id,
        first_discoverer_nickname=obj.first_discoverer_nickname,
        created_at=obj.created_at,
        discovered_at=discovered_at,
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
    discovered_at = db.scalar(
        select(PlayerDiscovery.discovered_at).where(
            PlayerDiscovery.user_id == user.id,
            PlayerDiscovery.object_id == obj.id,
        )
    )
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
        **object_out(obj, discovered_at=discovered_at, category_ids=object_category_ids(db, user.id, obj.id)).model_dump(),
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
    query = select(GameObject, PlayerDiscovery.discovered_at).join(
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
    category_ids_by_object = object_category_map(db, user.id, [item.id for item, _discovered_at in rows])
    return ObjectListResponse(
        items=[
            object_out(item, discovered_at=discovered_at, category_ids=category_ids_by_object.get(item.id, []))
            for item, discovered_at in rows
        ],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/object-categories", response_model=list[ObjectCategoryOut])
def list_object_categories(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ObjectCategoryOut]:
    categories = db.scalars(
        select(ObjectCategory).where(ObjectCategory.user_id == user.id).order_by(ObjectCategory.name.asc(), ObjectCategory.id.asc())
    ).all()
    return [category_out(category) for category in categories]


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
    assignments = db.scalars(
        select(ObjectCategoryAssignment).where(
            ObjectCategoryAssignment.user_id == user.id,
            ObjectCategoryAssignment.category_id == category_id,
        )
    ).all()
    for assignment in assignments:
        db.delete(assignment)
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
    return object_detail_out(db, user, obj)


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
    return object_out(obj, discovered_at=discovery.discovered_at, category_ids=category_ids)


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
        object_storage_count=storage_count,
        object_storage_limit=PLAYER_OBJECT_STORAGE_LIMIT,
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
        select(GameObject, PlayerDiscovery.discovered_at)
        .join(PlayerDiscovery, PlayerDiscovery.object_id == GameObject.id)
        .where(PlayerDiscovery.user_id == user.id, GameObject.id.in_(ids))
        .order_by(PlayerDiscovery.discovered_at.asc(), PlayerDiscovery.id.asc())
        .offset(start)
        .limit(page_size)
    ).all()
    category_ids_by_object = object_category_map(db, user.id, [item.id for item, _discovered_at in rows])
    if page == 1:
        user.sync_count += 1
    db.commit()
    return SyncPullResponse(
        items=[
            object_out(item, discovered_at=discovered_at, category_ids=category_ids_by_object.get(item.id, []))
            for item, discovered_at in rows
        ],
        page=page,
        page_size=page_size,
        total=total,
        sync_count_today=user.sync_count,
    )
