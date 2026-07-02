from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import aliased
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import GameObject, PlayerDiscovery, Recipe, User
from ..schemas import CraftFailureListResponse, CraftFailureOut, CraftRequest, CraftResponse
from ..security import get_current_user
from ..services.craft import PlazaIngredientInput, craft_objects
from .objects import object_category_ids, object_out

router = APIRouter(prefix="/craft", tags=["craft"])


def _craft_inputs(payload: CraftRequest) -> tuple[list[int], PlazaIngredientInput | None]:
    if payload.ingredient_sources is None:
        if payload.ingredient_ids is None:
            raise HTTPException(status_code=422, detail="缺少合成材料")
        return payload.ingredient_ids, None
    if payload.ingredient_ids is not None:
        raise HTTPException(status_code=400, detail="ingredient_ids 和 ingredient_sources 不能同时提供")
    owned = [item for item in payload.ingredient_sources if item.source == "owned"]
    plaza = [item for item in payload.ingredient_sources if item.source == "plaza"]
    if len(owned) != 1 or len(plaza) != 1:
        raise HTTPException(status_code=400, detail="广场合成必须包含 1 个自有对象和 1 个广场对象")
    plaza_source = plaza[0]
    if plaza_source.plaza_display_id is None:
        raise HTTPException(status_code=400, detail="缺少广场展示 ID")
    if owned[0].plaza_display_id is not None:
        raise HTTPException(status_code=400, detail="自有对象不能携带广场展示 ID")
    return [owned[0].object_id, plaza_source.object_id], PlazaIngredientInput(
        owned_object_id=owned[0].object_id,
        plaza_object_id=plaza_source.object_id,
        plaza_display_id=plaza_source.plaza_display_id,
    )


@router.get("/failures", response_model=CraftFailureListResponse)
def craft_failures(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CraftFailureListResponse:
    ingredient_a = aliased(GameObject)
    ingredient_b = aliased(GameObject)
    discovered_ids = select(PlayerDiscovery.object_id).where(PlayerDiscovery.user_id == user.id)
    filters = [
        Recipe.failed.is_(True),
        Recipe.ingredient_a_id.in_(discovered_ids),
        Recipe.ingredient_b_id.in_(discovered_ids),
    ]
    total = db.scalar(select(func.count(Recipe.id)).where(*filters)) or 0
    rows = db.execute(
        select(Recipe, ingredient_a, ingredient_b)
        .join(ingredient_a, ingredient_a.id == Recipe.ingredient_a_id)
        .join(ingredient_b, ingredient_b.id == Recipe.ingredient_b_id)
        .where(*filters)
        .order_by(Recipe.updated_at.desc(), Recipe.id.desc())
        .offset(offset)
        .limit(limit)
    ).all()
    return CraftFailureListResponse(
        items=[
            CraftFailureOut(
                id=recipe.id,
                operation=recipe.operation,  # type: ignore[arg-type]
                ingredient_a=object_out(a),
                ingredient_b=object_out(b),
                failure_reason=recipe.failure_reason,
                created_at=recipe.created_at,
                updated_at=recipe.updated_at,
            )
            for recipe, a, b in rows
        ],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post("", response_model=CraftResponse)
async def craft(
    payload: CraftRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CraftResponse:
    try:
        ingredient_ids, plaza_input = _craft_inputs(payload)
        result = await craft_objects(db, user, ingredient_ids, payload.operation, plaza_input)
        db.commit()
    except Exception:
        db.rollback()
        raise
    result_object = result["result"]
    discovered_at = None
    discovery_method = None
    category_ids: list[int] = []
    if result_object:
        discovery = db.execute(
            select(PlayerDiscovery.discovered_at, PlayerDiscovery.method).where(
                PlayerDiscovery.user_id == user.id,
                PlayerDiscovery.object_id == result_object.id,
            )
        ).one_or_none()
        if discovery:
            discovered_at = discovery[0]
            discovery_method = discovery[1]
        category_ids = object_category_ids(db, user.id, result_object.id)
    return CraftResponse(
        success=result["success"],
        result=object_out(
            result_object,
            discovered_at=discovered_at,
            discovery_method=discovery_method,
            viewer_user_id=user.id,
            category_ids=category_ids,
        ) if result_object else None,
        failure_reason=result["failure_reason"],
        cached=result["cached"],
        new_discovery=result["new_discovery"],
        first_discovery=result["first_discovery"],
        plaza_craft_remaining_today=result.get("plaza_craft_remaining_today"),
    )
