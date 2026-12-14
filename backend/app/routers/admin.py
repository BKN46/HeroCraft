from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime, timedelta
from types import SimpleNamespace

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import case, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased

from ..config import settings
from ..db import db_pool_snapshot, get_db, release_connection
from ..models import (
    AdminAudit,
    Battle,
    Friendship,
    GameObject,
    LLMTokenUsageRecord,
    LLMProviderProfile,
    LLMProviderSetting,
    PlayerDiscovery,
    PlazaDisplay,
    Recipe,
    User,
    utcnow,
)
from ..schemas import (
    AdminAuditListResponse,
    AdminAuditOut,
    AdminDailyContestUpdateRequest,
    AdminDailyContestUpdateResponse,
    AdminAddDiamondsRequest,
    AdminAddWishPointsRequest,
    AdminCraftPathResponse,
    AdminCraftPathStepOut,
    AdminCraftPathTreeNodeOut,
    AdminCustomBattleSceneActionRequest,
    AdminMetricsResponse,
    AdminLlmTokenUsageListResponse,
    AdminLlmTokenUsageOut,
    AdminLlmProviderOption,
    AdminLlmProviderSettingsResponse,
    AdminLlmProviderUpdateRequest,
    AdminLlmProviderProfileUpdateRequest,
    AdminGrantObjectRequest,
    AdminGrantObjectResponse,
    AdminObjectListResponse,
    AdminObjectUpdateRequest,
    AdminOverviewResponse,
    AdminPlazaDisplayRemoveResponse,
    AdminPlayerActionResponse,
    AdminPlayerBanRequest,
    AdminPlayerListResponse,
    AdminPlayerNicknameRequest,
    AdminPlayerOut,
    AdminRecipeListResponse,
    AdminRecipeCreateRequest,
    AdminRecipeOut,
    AdminRecipeUpdateRequest,
    AdminResetPasswordRequest,
    AdminRegenerateRecipeResponse,
    AdminSpeedrunMainChallengeRequest,
    AdminSpeedrunMainChallengeResponse,
    CustomBattleSceneManageOut,
    GameObjectOut,
    ObjectType,
    SpeedrunMainChallengeOut,
)
from ..security import hash_password, require_admin
from ..services.craft import RecipeCacheValue, recipe_cache_key, set_recipe_cache_value
from ..services.custom_battle_scenes import (
    admin_set_custom_scene_status,
    custom_scene_manage_payload,
    list_all_custom_scenes,
)
from ..services.craft_path import CraftPathResult, CraftPathTreeNode, shortest_craft_path
from ..services.daily_contest import contest_payload, ensure_daily_contest, update_today_contest_theme
from ..services.economy import STAMINA_MAX, settle_stamina, stamina_refresh_at
from ..services.easter_eggs import EASTER_EGG_SOURCE, EASTER_EGG_UNOPENED_REASON
from ..services.language import normalize_object_attrs, validate_failure_reason_language
from ..services.llm import LLMObjectResult, generate_craft_result, llm_failure_public_message
from ..services.llm_usage import token_usage_summary
from ..services.llm_providers import (
    LLM_PROVIDER_SETTING_KEY,
    activate_runtime_provider_profile,
    activate_runtime_provider,
    active_provider_name,
    configured_provider_options,
    set_persisted_provider,
    set_persisted_provider_profile,
)
from ..services.metrics import snapshot as metrics_snapshot
from ..services.nickname_review import NicknameReviewDecision, sync_public_nickname_snapshots, validate_player_nickname
from ..services.object_bans import ensure_object_not_banned
from ..services.object_catalog import ObjectCatalogFull, create_game_object
from ..services.player_objects import grant_discovery
from ..services.plaza import detach_plaza_display_uses
from ..services.speedruns import main_challenge_object, set_main_challenge_object
from ..services.scenes import custom_scene_external_id, scene_heat_counts
from .objects import object_out

router = APIRouter(prefix="/admin", tags=["admin"])


def _recipe_cache_set(recipe: Recipe) -> None:
    operation = recipe.operation if recipe.operation in {"add", "subtract"} else "add"
    key = recipe_cache_key(operation, recipe.ingredient_a_id, recipe.ingredient_b_id)  # type: ignore[arg-type]
    set_recipe_cache_value(
        key,
        RecipeCacheValue(
            failed=recipe.failed,
            result_object_id=recipe.result_object_id,
            failure_reason=recipe.failure_reason,
        ),
    )


def _json_object_or_none(raw: str | None) -> dict | None:
    if not raw:
        return None
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, dict) else None


def _llm_token_usage_out(record: LLMTokenUsageRecord) -> AdminLlmTokenUsageOut:
    return AdminLlmTokenUsageOut(
        id=record.id,
        request_id=record.request_id,
        user_id=record.user_id,
        source=record.source,
        feature=record.feature,
        operation=record.operation,
        provider=record.provider,
        model=record.model,
        is_mock=record.is_mock,
        attempt=record.attempt,
        status=record.status,
        prompt_tokens=record.prompt_tokens,
        completion_tokens=record.completion_tokens,
        total_tokens=record.total_tokens,
        diamonds_per_million_tokens=record.diamonds_per_million_tokens,
        raw_usage=_json_object_or_none(record.raw_usage_json),
        latency_ms=record.latency_ms,
        error_type=record.error_type,
        error_message=record.error_message,
        context=_json_object_or_none(record.context_json),
        created_at=record.created_at,
    )


def _recipe_key_values(operation: str, ingredient_a_id: int, ingredient_b_id: int) -> tuple[str, int, int]:
    normalized_operation = operation if operation in {"add", "subtract"} else "add"
    key = recipe_cache_key(normalized_operation, ingredient_a_id, ingredient_b_id)  # type: ignore[arg-type]
    return key


def _recipe_out(recipe: Recipe, ingredient_a: GameObject, ingredient_b: GameObject, result: GameObject | None) -> AdminRecipeOut:
    return AdminRecipeOut(
        id=recipe.id,
        operation=recipe.operation,  # type: ignore[arg-type]
        ingredient_a=object_out(ingredient_a),
        ingredient_b=object_out(ingredient_b),
        result=object_out(result) if result else None,
        failed=recipe.failed,
        failure_reason=recipe.failure_reason,
        llm_raw_response=recipe.llm_raw_response,
        llm_latency_ms=recipe.llm_latency_ms,
        created_at=recipe.created_at,
        updated_at=recipe.updated_at,
    )


def _craft_path_object_ids(result: CraftPathResult) -> set[int]:
    object_ids = {result.target_object_id, *result.base_object_ids}
    for step in result.steps:
        object_ids.update((step.ingredient_a_id, step.ingredient_b_id, step.result_object_id))
    return object_ids


def _craft_path_tree_out(
    node: CraftPathTreeNode,
    objects_by_id: dict[int, GameObject],
) -> AdminCraftPathTreeNodeOut:
    recipe = node.recipe
    return AdminCraftPathTreeNodeOut(
        object=object_out(objects_by_id[node.object_id]),
        recipe_id=recipe.id if recipe else None,
        operation=recipe.operation if recipe else None,  # type: ignore[arg-type]
        ingredient_a=_craft_path_tree_out(node.ingredient_a, objects_by_id) if node.ingredient_a else None,
        ingredient_b=_craft_path_tree_out(node.ingredient_b, objects_by_id) if node.ingredient_b else None,
        is_base=node.is_base,
    )


def _craft_path_response(db: Session, target: GameObject, result: CraftPathResult) -> AdminCraftPathResponse:
    objects = db.scalars(select(GameObject).where(GameObject.id.in_(_craft_path_object_ids(result)))).all()
    objects_by_id = {obj.id: obj for obj in objects}
    return AdminCraftPathResponse(
        target=object_out(target),
        reachable=result.reachable,
        elapsed_ms=result.elapsed_ms,
        tree_step_count=result.tree_step_count,
        unique_step_count=result.unique_step_count,
        scanned_recipe_count=result.scanned_recipe_count,
        base_object_ids=result.base_object_ids,
        steps=[
            AdminCraftPathStepOut(
                step=step.step,
                recipe_id=step.recipe_id,
                operation=step.operation,  # type: ignore[arg-type]
                ingredient_a=object_out(objects_by_id[step.ingredient_a_id]),
                ingredient_b=object_out(objects_by_id[step.ingredient_b_id]),
                result=object_out(objects_by_id[step.result_object_id]),
            )
            for step in result.steps
        ],
        tree=_craft_path_tree_out(result.tree, objects_by_id) if result.tree else None,
    )


def _audit(db: Session, admin: User, action: str, target: str, detail: dict) -> None:
    db.add(
        AdminAudit(
            admin_user_id=admin.id,
            action=action,
            target=target,
            detail_json=json.dumps(detail, ensure_ascii=False, sort_keys=True),
        )
    )


def _admin_speedrun_main_challenge_out(db: Session) -> SpeedrunMainChallengeOut:
    object_id, obj, detail = main_challenge_object(db)
    return SpeedrunMainChallengeOut(
        object_id=object_id,
        object=object_out(obj) if obj is not None else None,
        detail=detail,
    )


def _player_out(db: Session, user: User) -> AdminPlayerOut:
    settle_stamina(user)
    discovered_count = (
        db.scalar(select(func.count(PlayerDiscovery.id)).where(PlayerDiscovery.user_id == user.id)) or 0
    )
    battle_count = (
        db.scalar(
            select(func.count(Battle.id)).where(or_(Battle.attacker_id == user.id, Battle.defender_id == user.id))
        )
        or 0
    )
    friends = (
        db.scalar(
            select(func.count(Friendship.id)).where(
                or_(Friendship.user_a_id == user.id, Friendship.user_b_id == user.id)
            )
        )
        or 0
    )
    return AdminPlayerOut(
        id=user.id,
        login=user.login,
        nickname=user.nickname,
        is_admin=user.is_admin,
        is_banned=user.is_banned,
        battle_chances=user.battle_chances,
        stamina=user.stamina,
        stamina_max=STAMINA_MAX,
        stamina_refresh_at=stamina_refresh_at(user),
        permanent_stamina=user.permanent_stamina,
        diamonds=user.diamonds,
        wish_points=int(getattr(user, "wish_points", 0) or 0),
        discovered_count=discovered_count,
        battle_count=battle_count,
        friend_count=friends,
        created_at=user.created_at,
        updated_at=user.updated_at,
        last_login_at=user.last_login_at,
        last_login_ip=user.last_login_ip,
    )


def _get_recipe_joined(db: Session, recipe_id: int) -> tuple[Recipe, GameObject, GameObject, GameObject | None]:
    ingredient_a = aliased(GameObject)
    ingredient_b = aliased(GameObject)
    result_obj = aliased(GameObject)
    row = db.execute(
        select(Recipe, ingredient_a, ingredient_b, result_obj)
        .join(ingredient_a, ingredient_a.id == Recipe.ingredient_a_id)
        .join(ingredient_b, ingredient_b.id == Recipe.ingredient_b_id)
        .outerjoin(result_obj, result_obj.id == Recipe.result_object_id)
        .where(Recipe.id == recipe_id)
    ).first()
    if not row:
        raise HTTPException(status_code=404, detail="配方不存在")
    recipe, a, b, result = row
    return recipe, a, b, result


@router.get("/overview", response_model=AdminOverviewResponse)
def overview(
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminOverviewResponse:
    active_since = utcnow() - timedelta(hours=24)
    return AdminOverviewResponse(
        registered_player_count=db.scalar(select(func.count(User.id)).where(User.is_admin.is_(False))) or 0,
        active_player_24h_count=db.scalar(
            select(func.count(User.id)).where(
                User.is_admin.is_(False),
                User.last_login_at.is_not(None),
                User.last_login_at >= active_since,
            )
        )
        or 0,
        object_count=db.scalar(select(func.count(GameObject.id))) or 0,
        recipe_count=db.scalar(select(func.count(Recipe.id))) or 0,
    )


@router.get("/players", response_model=AdminPlayerListResponse)
def list_players(
    q: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminPlayerListResponse:
    query = select(User)
    count_query = select(func.count(User.id))
    if q and q.strip():
        term = q.strip()
        like = f"%{term}%"
        conditions = [
            User.login.like(like),
            User.nickname.like(like),
            User.last_login_ip.like(like),
        ]
        if term.isdigit():
            conditions.append(User.id == int(term))
        query = query.where(or_(*conditions))
        count_query = count_query.where(or_(*conditions))
    users = db.scalars(query.order_by(User.id.desc()).offset(offset).limit(limit)).all()
    return AdminPlayerListResponse(
        items=[_player_out(db, user) for user in users],
        total=db.scalar(count_query) or 0,
        limit=limit,
        offset=offset,
    )


@router.get("/players/{user_id}", response_model=AdminPlayerOut)
def player_detail(
    user_id: int,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminPlayerOut:
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="玩家不存在")
    return _player_out(db, user)


@router.post("/players/{user_id}/diamonds", response_model=AdminPlayerActionResponse)
def add_player_diamonds(
    user_id: int,
    payload: AdminAddDiamondsRequest,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminPlayerActionResponse:
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="玩家不存在")
    before = user.diamonds
    user.diamonds += payload.amount
    _audit(
        db,
        admin,
        "add_player_diamonds",
        f"user:{user.id}",
        {
            "login": user.login,
            "nickname": user.nickname,
            "amount": payload.amount,
            "before": before,
            "after": user.diamonds,
            "note": payload.note,
        },
    )
    db.commit()
    db.refresh(user)
    return AdminPlayerActionResponse(player=_player_out(db, user))


@router.post("/players/{user_id}/wish-points", response_model=AdminPlayerActionResponse)
def add_player_wish_points(
    user_id: int,
    payload: AdminAddWishPointsRequest,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminPlayerActionResponse:
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="玩家不存在")
    before = int(getattr(user, "wish_points", 0) or 0)
    user.wish_points = before + payload.amount
    _audit(
        db,
        admin,
        "add_player_wish_points",
        f"user:{user.id}",
        {
            "login": user.login,
            "nickname": user.nickname,
            "amount": payload.amount,
            "before": before,
            "after": user.wish_points,
            "note": payload.note,
        },
    )
    db.commit()
    db.refresh(user)
    return AdminPlayerActionResponse(player=_player_out(db, user))


@router.patch("/players/{user_id}/ban", response_model=AdminPlayerActionResponse)
def set_player_ban(
    user_id: int,
    payload: AdminPlayerBanRequest,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminPlayerActionResponse:
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="玩家不存在")
    if user.id == admin.id:
        raise HTTPException(status_code=400, detail="不能封禁当前管理员账号")
    if user.is_admin:
        raise HTTPException(status_code=400, detail="不能封禁管理员账号")
    before = user.is_banned
    user.is_banned = payload.is_banned
    note = payload.note.strip() if payload.note else None
    _audit(
        db,
        admin,
        "ban_player" if user.is_banned else "unban_player",
        f"user:{user.id}",
        {
            "login": user.login,
            "nickname": user.nickname,
            "before": before,
            "after": user.is_banned,
            "note": note,
        },
    )
    db.commit()
    db.refresh(user)
    return AdminPlayerActionResponse(player=_player_out(db, user))


@router.patch("/players/{user_id}/nickname", response_model=AdminPlayerActionResponse)
def update_player_nickname(
    user_id: int,
    payload: AdminPlayerNicknameRequest,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminPlayerActionResponse:
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="玩家不存在")
    try:
        nickname = validate_player_nickname(payload.nickname)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    old_nickname = user.nickname
    if old_nickname == nickname:
        return AdminPlayerActionResponse(player=_player_out(db, user))
    decision = NicknameReviewDecision(
        user_id=user.id,
        old_nickname=old_nickname,
        categories=[],
        reason="管理员手动修改昵称",
        source="admin",
    )
    try:
        user.nickname = nickname
        cleanup = sync_public_nickname_snapshots(db, user_id=user.id, nickname=nickname)
        _audit(
            db,
            admin,
            "update_player_nickname",
            f"user:{user.id}",
            {
                "login": user.login,
                "old_nickname": old_nickname,
                "new_nickname": nickname,
                "decision": asdict(decision),
                "cleanup": asdict(cleanup),
            },
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="昵称已存在") from exc
    db.refresh(user)
    return AdminPlayerActionResponse(player=_player_out(db, user))


@router.post("/players/{user_id}/password/reset", response_model=AdminPlayerActionResponse)
def reset_player_password(
    user_id: int,
    payload: AdminResetPasswordRequest,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminPlayerActionResponse:
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="玩家不存在")
    user.password_hash = hash_password(payload.new_password)
    _audit(
        db,
        admin,
        "reset_player_password",
        f"user:{user.id}",
        {"login": user.login, "nickname": user.nickname},
    )
    db.commit()
    db.refresh(user)
    return AdminPlayerActionResponse(player=_player_out(db, user))


@router.post("/players/{user_id}/objects", response_model=AdminGrantObjectResponse)
def grant_player_object(
    user_id: int,
    payload: AdminGrantObjectRequest,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminGrantObjectResponse:
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="玩家不存在")
    obj = db.get(GameObject, payload.object_id)
    if not obj:
        raise HTTPException(status_code=404, detail="对象不存在")
    ensure_object_not_banned(obj, "发放")
    granted = grant_discovery(db, user, obj, "admin_grant", ignore_storage_limit=True)
    note = payload.note.strip() if payload.note else None
    _audit(
        db,
        admin,
        "grant_player_object",
        f"user:{user.id}",
        {
            "login": user.login,
            "nickname": user.nickname,
            "object_id": obj.id,
            "object_name": obj.name,
            "object_type": obj.type,
            "object_source": obj.source,
            "granted": granted,
            "note": note,
        },
    )
    db.commit()
    db.refresh(user)
    db.refresh(obj)
    return AdminGrantObjectResponse(player=_player_out(db, user), object=object_out(obj), granted=granted)


@router.get("/audits", response_model=AdminAuditListResponse)
def list_audits(
    action: str | None = None,
    target: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminAuditListResponse:
    admin_user = aliased(User)
    query = select(AdminAudit, admin_user).outerjoin(admin_user, admin_user.id == AdminAudit.admin_user_id)
    count_query = select(func.count(AdminAudit.id))
    if action:
        query = query.where(AdminAudit.action == action)
        count_query = count_query.where(AdminAudit.action == action)
    if target:
        like = f"%{target.strip()}%"
        query = query.where(AdminAudit.target.like(like))
        count_query = count_query.where(AdminAudit.target.like(like))
    rows = db.execute(query.order_by(AdminAudit.id.desc()).offset(offset).limit(limit)).all()
    return AdminAuditListResponse(
        items=[
            AdminAuditOut(
                id=audit.id,
                admin_user_id=audit.admin_user_id,
                admin_nickname=user.nickname if user else None,
                action=audit.action,
                target=audit.target,
                detail_json=audit.detail_json,
                created_at=audit.created_at,
            )
            for audit, user in rows
        ],
        total=db.scalar(count_query) or 0,
        limit=limit,
        offset=offset,
    )


@router.get("/llm-token-usage", response_model=AdminLlmTokenUsageListResponse)
def llm_token_usage(
    user_id: int | None = Query(default=None, ge=1),
    feature: str | None = Query(default=None, max_length=80),
    model: str | None = Query(default=None, max_length=120),
    status: str | None = Query(default=None, max_length=32),
    created_from: datetime | None = Query(default=None),
    created_to: datetime | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminLlmTokenUsageListResponse:
    filters = []
    if user_id is not None:
        filters.append(LLMTokenUsageRecord.user_id == user_id)
    if feature:
        filters.append(LLMTokenUsageRecord.feature == feature)
    if model:
        filters.append(LLMTokenUsageRecord.model == model)
    if status:
        filters.append(LLMTokenUsageRecord.status == status)
    if created_from is not None:
        filters.append(LLMTokenUsageRecord.created_at >= created_from)
    if created_to is not None:
        filters.append(LLMTokenUsageRecord.created_at <= created_to)
    total = db.scalar(select(func.count(LLMTokenUsageRecord.id)).where(*filters)) or 0
    records = db.scalars(
        select(LLMTokenUsageRecord)
        .where(*filters)
        .order_by(LLMTokenUsageRecord.created_at.desc(), LLMTokenUsageRecord.id.desc())
        .offset(offset)
        .limit(limit)
    ).all()
    return AdminLlmTokenUsageListResponse(
        items=[_llm_token_usage_out(record) for record in records],
        total=total,
        limit=limit,
        offset=offset,
    )


def _llm_provider_settings_response(db: Session) -> AdminLlmProviderSettingsResponse:
    row = db.get(LLMProviderSetting, LLM_PROVIDER_SETTING_KEY)
    profiles = {
        profile.provider: profile
        for profile in db.scalars(select(LLMProviderProfile)).all()
    }
    options = configured_provider_options()
    return AdminLlmProviderSettingsResponse(
        active_provider=active_provider_name(),
        options=[
            AdminLlmProviderOption(
                name=option.name,
                label=option.label,
                model=option.model,
                configured=option.configured,
                available=option.configured or settings.llm_mock,
                request_parameters=option.request_parameters,
                diamonds_per_million_tokens=option.diamonds_per_million_tokens,
                updated_at=profiles[option.name].updated_at if option.name in profiles else None,
            )
            for option in options
        ],
        updated_at=row.updated_at if row is not None else None,
    )


@router.get("/llm-provider", response_model=AdminLlmProviderSettingsResponse)
def llm_provider_settings(
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminLlmProviderSettingsResponse:
    return _llm_provider_settings_response(db)


@router.patch("/llm-provider", response_model=AdminLlmProviderSettingsResponse)
def update_llm_provider(
    payload: AdminLlmProviderUpdateRequest,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminLlmProviderSettingsResponse:
    before = active_provider_name()
    try:
        row = set_persisted_provider(db, payload.provider, updated_by_user_id=admin.id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _audit(
        db,
        admin,
        "switch_llm_provider",
        f"llm_provider:{row.key}",
        {"before": before, "after": row.provider},
    )
    db.commit()
    activate_runtime_provider(row.provider)
    return _llm_provider_settings_response(db)


@router.patch("/llm-provider/{provider}/profile", response_model=AdminLlmProviderSettingsResponse)
def update_llm_provider_profile(
    provider: str,
    payload: AdminLlmProviderProfileUpdateRequest,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminLlmProviderSettingsResponse:
    normalized_provider = provider.strip().lower()
    before = next(
        (option for option in configured_provider_options() if option.name == normalized_provider),
        None,
    )
    try:
        row = set_persisted_provider_profile(
            db,
            provider,
            model=payload.model,
            request_parameters=payload.request_parameters,
            diamonds_per_million_tokens=payload.diamonds_per_million_tokens,
            updated_by_user_id=admin.id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _audit(
        db,
        admin,
        "update_llm_provider_profile",
        f"llm_provider:{row.provider}",
        {
            "before": {
                "model": before.model if before else None,
                "diamonds_per_million_tokens": before.diamonds_per_million_tokens if before else None,
                "request_parameter_keys": sorted(before.request_parameters) if before else [],
            },
            "after": {
                "model": row.model,
                "diamonds_per_million_tokens": row.diamonds_per_million_tokens,
                "request_parameter_keys": sorted(payload.request_parameters),
            },
        },
    )
    db.commit()
    activate_runtime_provider_profile(row)
    return _llm_provider_settings_response(db)


@router.get("/metrics", response_model=AdminMetricsResponse)
def metrics(_admin: User = Depends(require_admin), db: Session = Depends(get_db)) -> dict:
    payload = metrics_snapshot()
    db_pool = db_pool_snapshot()
    checkout_wait = payload["timers"].get("db_pool.checkout_wait_ms", {})
    db_pool["checkout_wait_avg_ms"] = checkout_wait.get("avg_ms", 0)
    db_pool["checkout_wait_max_ms"] = checkout_wait.get("max_ms", 0)
    db_pool["timeout_count"] = payload["counters"].get("db_pool.timeouts", 0)
    payload["db_pool"] = db_pool
    payload["llm_token_usage"] = token_usage_summary(db)
    return payload


@router.patch("/daily-contest/today", response_model=AdminDailyContestUpdateResponse)
async def update_daily_contest_theme(
    payload: AdminDailyContestUpdateRequest,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminDailyContestUpdateResponse:
    before = contest_payload(await ensure_daily_contest(db))
    try:
        contest, cleared = await update_today_contest_theme(
            db,
            title=payload.title,
            description=payload.description,
            judging_goal=payload.judging_goal,
            constraints=payload.constraints,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="日赛主题必须使用简体中文，且限制条件为 2 到 4 条") from exc
    after = contest_payload(contest)
    _audit(db, admin, "update_daily_contest", f"daily_contest:{contest.id}", {"before": before, "after": after, "cleared": cleared})
    db.commit()
    return AdminDailyContestUpdateResponse(contest=after, cleared_submissions=cleared)


@router.get("/speedruns/main-challenge", response_model=AdminSpeedrunMainChallengeResponse)
def get_speedrun_main_challenge(
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminSpeedrunMainChallengeResponse:
    return AdminSpeedrunMainChallengeResponse(main_challenge=_admin_speedrun_main_challenge_out(db))


@router.patch("/speedruns/main-challenge", response_model=AdminSpeedrunMainChallengeResponse)
def update_speedrun_main_challenge(
    payload: AdminSpeedrunMainChallengeRequest,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminSpeedrunMainChallengeResponse:
    before = _admin_speedrun_main_challenge_out(db).model_dump(mode="json")
    object_id, obj = set_main_challenge_object(db, admin, payload.object_id)
    after = {
        "object_id": object_id,
        "object": object_out(obj).model_dump(mode="json"),
        "detail": None,
    }
    _audit(db, admin, "update_speedrun_main_challenge", f"object:{object_id}", {"before": before, "after": after})
    db.commit()
    return AdminSpeedrunMainChallengeResponse(main_challenge=_admin_speedrun_main_challenge_out(db))


@router.get("/battle-scenes/custom", response_model=list[CustomBattleSceneManageOut])
def admin_custom_battle_scenes(
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[CustomBattleSceneManageOut]:
    return [CustomBattleSceneManageOut(**item) for item in list_all_custom_scenes(db)]


@router.patch("/battle-scenes/custom/{scene_id}", response_model=CustomBattleSceneManageOut)
def admin_update_custom_battle_scene(
    scene_id: int,
    payload: AdminCustomBattleSceneActionRequest,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> CustomBattleSceneManageOut:
    reason = payload.reason.strip()
    if not reason:
        raise HTTPException(status_code=400, detail="必须填写操作原因")
    scene = admin_set_custom_scene_status(
        db,
        admin,
        scene_id,
        status=payload.status,
        reason=reason,
    )
    creator = db.get(User, scene.creator_user_id)
    nickname = creator.nickname if creator else f"玩家#{scene.creator_user_id}"
    heat = scene_heat_counts(db).get(custom_scene_external_id(scene.id), 0)
    return CustomBattleSceneManageOut(**custom_scene_manage_payload(scene, nickname, heat=heat))


@router.delete("/plaza/displays/{display_id}", response_model=AdminPlazaDisplayRemoveResponse)
def remove_plaza_display(
    display_id: int,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminPlazaDisplayRemoveResponse:
    row = db.execute(
        select(PlazaDisplay, GameObject, User)
        .join(GameObject, GameObject.id == PlazaDisplay.object_id)
        .join(User, User.id == PlazaDisplay.user_id)
        .where(PlazaDisplay.id == display_id)
    ).first()
    if not row:
        raise HTTPException(status_code=404, detail="广场展示不存在")
    display, obj, owner = row
    removed = {
        "display_id": display.id,
        "user_id": display.user_id,
        "nickname": owner.nickname,
        "object_id": display.object_id,
        "object_name": obj.name,
        "object_type": obj.type,
        "created_at": display.created_at.isoformat(),
        "updated_at": display.updated_at.isoformat(),
    }
    _audit(db, admin, "remove_plaza_display", f"plaza_display:{display.id}", removed)
    detach_plaza_display_uses(db, display.id)
    db.delete(display)
    db.commit()
    return AdminPlazaDisplayRemoveResponse(
        ok=True,
        removed_display_id=removed["display_id"],
        user_id=removed["user_id"],
        object_id=removed["object_id"],
    )


@router.get("/recipes", response_model=AdminRecipeListResponse)
def list_recipes(
    q: str | None = None,
    status: str = Query(default="all", pattern="^(all|success|failed)$"),
    result_type: ObjectType | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminRecipeListResponse:
    ingredient_a = aliased(GameObject)
    ingredient_b = aliased(GameObject)
    result_obj = aliased(GameObject)
    conditions = []
    if status == "success":
        conditions.append(Recipe.failed.is_(False))
    elif status == "failed":
        conditions.append(Recipe.failed.is_(True))
    if result_type is not None:
        conditions.append(result_obj.type == result_type)
    if q:
        like = f"%{q.strip()}%"
        conditions.append(or_(ingredient_a.name.like(like), ingredient_b.name.like(like), result_obj.name.like(like)))

    base = (
        select(Recipe, ingredient_a, ingredient_b, result_obj)
        .join(ingredient_a, ingredient_a.id == Recipe.ingredient_a_id)
        .join(ingredient_b, ingredient_b.id == Recipe.ingredient_b_id)
        .outerjoin(result_obj, result_obj.id == Recipe.result_object_id)
    )
    count_query = (
        select(func.count(Recipe.id))
        .join(ingredient_a, ingredient_a.id == Recipe.ingredient_a_id)
        .join(ingredient_b, ingredient_b.id == Recipe.ingredient_b_id)
        .outerjoin(result_obj, result_obj.id == Recipe.result_object_id)
    )
    for condition in conditions:
        base = base.where(condition)
        count_query = count_query.where(condition)

    rows = db.execute(base.order_by(Recipe.id.desc()).offset(offset).limit(limit)).all()
    total = db.scalar(count_query) or 0
    return AdminRecipeListResponse(
        items=[_recipe_out(recipe, a, b, result) for recipe, a, b, result in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post("/recipes", response_model=AdminRecipeOut)
def create_recipe(
    payload: AdminRecipeCreateRequest,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminRecipeOut:
    operation, ingredient_a_id, ingredient_b_id = _recipe_key_values(
        payload.operation,
        payload.ingredient_a_id,
        payload.ingredient_b_id,
    )
    ingredient_a = db.get(GameObject, ingredient_a_id)
    ingredient_b = db.get(GameObject, ingredient_b_id)
    if ingredient_a is None or ingredient_b is None:
        raise HTTPException(status_code=404, detail="配方材料不存在")
    ensure_object_not_banned(ingredient_a, "作为配方材料")
    ensure_object_not_banned(ingredient_b, "作为配方材料")
    existing = db.scalar(
        select(Recipe).where(
            Recipe.operation == operation,
            Recipe.ingredient_a_id == ingredient_a_id,
            Recipe.ingredient_b_id == ingredient_b_id,
        )
    )
    if existing is not None:
        raise HTTPException(status_code=409, detail="该配方已存在")

    result_obj: GameObject | None = None
    failure_reason: str | None = None
    if payload.failed:
        if payload.result_object_id is not None:
            raise HTTPException(status_code=400, detail="失败配方不能同时设置产物")
        try:
            failure_reason = validate_failure_reason_language(payload.failure_reason or "管理员手动标记失败")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="失败原因必须使用简体中文") from exc
    else:
        if payload.result_object_id is None:
            raise HTTPException(status_code=400, detail="成功配方必须设置结果对象")
        result_obj = db.get(GameObject, payload.result_object_id)
        if result_obj is None:
            raise HTTPException(status_code=404, detail="结果对象不存在")
        ensure_object_not_banned(result_obj, "作为配方结果")

    recipe = Recipe(
        operation=operation,
        ingredient_a_id=ingredient_a_id,
        ingredient_b_id=ingredient_b_id,
        result_object_id=result_obj.id if result_obj else None,
        failed=payload.failed,
        failure_reason=failure_reason,
        llm_raw_response=None,
        llm_latency_ms=None,
    )
    db.add(recipe)
    db.flush()
    _audit(
        db,
        admin,
        "create_recipe",
        f"recipe:{recipe.id}",
        {
            "operation": operation,
            "ingredient_a_id": ingredient_a_id,
            "ingredient_b_id": ingredient_b_id,
            "result_object_id": recipe.result_object_id,
            "failed": recipe.failed,
            "failure_reason": recipe.failure_reason,
        },
    )
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="该配方已存在") from exc
    _recipe_cache_set(recipe)
    recipe, ingredient_a, ingredient_b, result = _get_recipe_joined(db, recipe.id)
    return _recipe_out(recipe, ingredient_a, ingredient_b, result)


@router.get("/objects", response_model=AdminObjectListResponse)
def list_objects(
    q: str | None = None,
    type: ObjectType | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminObjectListResponse:
    query = select(GameObject)
    count_query = select(func.count(GameObject.id))
    conditions = []
    if q and q.strip():
        term = q.strip()
        like = f"%{term}%"
        term_conditions = [GameObject.name.like(like)]
        if term.isdigit():
            term_conditions.append(GameObject.id == int(term))
        conditions.append(or_(*term_conditions))
    if type is not None:
        conditions.append(GameObject.type == type)
    for condition in conditions:
        query = query.where(condition)
        count_query = count_query.where(condition)
    order_by = []
    if q and q.strip():
        term = q.strip()
        if term.isdigit():
            order_by.append(case((GameObject.id == int(term), 0), else_=1))
        order_by.append(case((GameObject.name == term, 0), else_=1))
    objects = db.scalars(query.order_by(*order_by, GameObject.id.desc()).offset(offset).limit(limit)).all()
    return AdminObjectListResponse(
        items=[object_out(obj) for obj in objects],
        total=db.scalar(count_query) or 0,
        limit=limit,
        offset=offset,
    )


@router.get("/objects/{object_id}/craft-path", response_model=AdminCraftPathResponse)
def object_craft_path(
    object_id: int,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminCraftPathResponse:
    target = db.get(GameObject, object_id)
    if target is None:
        raise HTTPException(status_code=404, detail="对象不存在")
    result = shortest_craft_path(db, object_id)
    return _craft_path_response(db, target, result)


@router.patch("/objects/{object_id}", response_model=GameObjectOut)
def update_object(
    object_id: int,
    payload: AdminObjectUpdateRequest,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> GameObjectOut:
    obj = db.get(GameObject, object_id)
    if not obj:
        raise HTTPException(status_code=404, detail="对象不存在")
    before = {
        "name": obj.name,
        "emoji": obj.emoji,
        "type": obj.type,
        "description": obj.description,
        "character_summary": obj.character_summary,
        "background": obj.background,
        "specialty": obj.specialty,
        "weakness": obj.weakness,
        "is_banned": obj.is_banned,
        "ban_reason": obj.ban_reason,
        "banned_at": obj.banned_at.isoformat() if obj.banned_at else None,
        "banned_by_user_id": obj.banned_by_user_id,
    }
    raw_updates = payload.model_dump(exclude_unset=True)
    ban_requested = "is_banned" in raw_updates or "ban_reason" in raw_updates
    text_updates = {key: value for key, value in raw_updates.items() if key not in {"is_banned", "ban_reason"}}
    gameplay_edit_requested = any(
        key in text_updates
        for key in ("name", "emoji", "type", "description", "character_summary", "background", "specialty", "weakness")
    )
    updates = normalize_object_attrs(text_updates)
    if "ban_reason" in raw_updates:
        reason = raw_updates["ban_reason"]
        updates["ban_reason"] = str(reason).strip() if reason is not None and str(reason).strip() else None
    if "is_banned" in raw_updates:
        updates["is_banned"] = bool(raw_updates["is_banned"])
    try:
        normalize_object_attrs(
            {
                key: value
                for key, value in {**before, **updates}.items()
                if key not in {"is_banned", "ban_reason", "banned_at", "banned_by_user_id"}
            }
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="对象文本格式不符合要求") from exc
    if updates.get("ban_reason"):
        try:
            updates["ban_reason"] = validate_failure_reason_language(str(updates["ban_reason"]))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="封禁原因必须使用简体中文") from exc
    for key, value in updates.items():
        setattr(obj, key, value)
    if "is_banned" in updates:
        if obj.is_banned:
            obj.banned_at = utcnow()
            obj.banned_by_user_id = admin.id
        else:
            obj.ban_reason = None
            obj.banned_at = None
            obj.banned_by_user_id = None
    if obj.type not in {"equipment", "creature"}:
        obj.character_summary = None
        obj.background = None
        obj.specialty = None
        obj.weakness = None
    elif obj.type == "equipment":
        obj.character_summary = None
    should_validate_gameplay_fields = gameplay_edit_requested or not ban_requested
    if should_validate_gameplay_fields and obj.type in {"equipment", "creature"} and not obj.description:
        raise HTTPException(status_code=400, detail="装备和生物必须有描述")
    if should_validate_gameplay_fields and obj.type == "equipment":
        missing = [
            key
            for key in ("background", "specialty", "weakness")
            if getattr(obj, key) in (None, "")
        ]
        if missing:
            raise HTTPException(status_code=400, detail=f"装备缺少字段：{', '.join(missing)}")
    if should_validate_gameplay_fields and obj.type == "creature":
        missing = [
            key
            for key in ("character_summary", "background", "specialty", "weakness")
            if getattr(obj, key) in (None, "")
        ]
        if missing:
            raise HTTPException(status_code=400, detail=f"生物缺少字段：{', '.join(missing)}")
    action = "update_object"
    if ban_requested and "is_banned" in updates:
        action = "ban_object" if obj.is_banned else "unban_object"
    _audit(db, admin, action, f"object:{obj.id}", {"before": before, "after": updates})
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="对象名称与类型已存在") from exc
    db.refresh(obj)
    return object_out(obj)


@router.patch("/recipes/{recipe_id}", response_model=AdminRecipeOut)
def update_recipe(
    recipe_id: int,
    payload: AdminRecipeUpdateRequest,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminRecipeOut:
    recipe, ingredient_a, ingredient_b, _ = _get_recipe_joined(db, recipe_id)
    before = {
        "failed": recipe.failed,
        "result_object_id": recipe.result_object_id,
        "failure_reason": recipe.failure_reason,
    }
    updates = payload.model_dump(exclude_unset=True)
    if payload.failed is True and payload.result_object_id is not None:
        raise HTTPException(status_code=400, detail="失败配方不能同时设置产物")
    if payload.result_object_id is not None:
        result_obj = db.get(GameObject, payload.result_object_id)
        if not result_obj:
            raise HTTPException(status_code=404, detail="结果对象不存在")
        ensure_object_not_banned(result_obj, "作为配方结果")
        recipe.result_object_id = result_obj.id
        recipe.failed = False
        recipe.failure_reason = None
    if payload.failed is True:
        recipe.failed = True
        recipe.result_object_id = None
        try:
            recipe.failure_reason = validate_failure_reason_language(payload.failure_reason or "管理员手动标记失败")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="失败原因必须使用简体中文") from exc
    elif payload.failed is False:
        if recipe.result_object_id is None:
            raise HTTPException(status_code=400, detail="成功配方必须设置结果对象")
        recipe.failed = False
        recipe.failure_reason = None
    if payload.failure_reason is not None and recipe.failed:
        try:
            recipe.failure_reason = validate_failure_reason_language(payload.failure_reason)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="失败原因必须使用简体中文") from exc
    if any(key in updates for key in ("failed", "result_object_id", "failure_reason")):
        recipe.llm_raw_response = None
        recipe.llm_latency_ms = None
    _audit(db, admin, "update_recipe", f"recipe:{recipe.id}", {"before": before, "after": updates})
    db.commit()
    _recipe_cache_set(recipe)
    recipe, ingredient_a, ingredient_b, result = _get_recipe_joined(db, recipe_id)
    return _recipe_out(recipe, ingredient_a, ingredient_b, result)


def _object_from_llm(db: Session, admin: User, result: LLMObjectResult) -> tuple[GameObject, bool]:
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
            first_discoverer_id=admin.id,
            first_discoverer_nickname=admin.nickname,
        )
    except ObjectCatalogFull as exc:
        raise HTTPException(status_code=507, detail="对象目录容量已满，暂时无法创建新对象") from exc
    return obj, True


def _llm_object_snapshot(obj: GameObject) -> GameObject:
    return SimpleNamespace(
        id=obj.id,
        name=obj.name,
        emoji=obj.emoji,
        type=obj.type,
        description=obj.description,
        background=obj.background,
    )  # type: ignore[return-value]


@router.post("/recipes/{recipe_id}/regenerate", response_model=AdminRegenerateRecipeResponse)
async def regenerate_recipe(
    recipe_id: int,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminRegenerateRecipeResponse:
    admin_id = admin.id
    recipe, ingredient_a, ingredient_b, _ = _get_recipe_joined(db, recipe_id)
    before = {
        "failed": recipe.failed,
        "result_object_id": recipe.result_object_id,
        "failure_reason": recipe.failure_reason,
    }
    operation = recipe.operation if recipe.operation in {"add", "subtract"} else "add"
    ingredient_a_id = ingredient_a.id
    ingredient_b_id = ingredient_b.id
    llm_ingredient_a = _llm_object_snapshot(ingredient_a)
    llm_ingredient_b = _llm_object_snapshot(ingredient_b)
    release_connection(db, commit=False)
    try:
        timed = await generate_craft_result(  # type: ignore[arg-type]
            llm_ingredient_a,
            llm_ingredient_b,
            operation,
            user_id=admin_id,
            source="admin",
            context={"recipe_id": recipe_id, "ingredient_ids": [ingredient_a_id, ingredient_b_id]},
        )
    except RuntimeError as exc:
        raise HTTPException(
            status_code=502,
            detail=llm_failure_public_message(exc, "合成生成暂时失败，请稍后重试"),
        ) from exc
    result = timed.data
    assert isinstance(result, LLMObjectResult)
    recipe, ingredient_a, ingredient_b, _ = _get_recipe_joined(db, recipe_id)
    if ingredient_a.id != ingredient_a_id or ingredient_b.id != ingredient_b_id:
        raise HTTPException(status_code=409, detail="配方材料已变化，请重新打开后再生成")
    admin = db.get(User, admin_id)
    if admin is None or not admin.is_admin:
        raise HTTPException(status_code=403, detail="需要管理员权限")
    first_discovery = False
    if result.success:
        obj, first_discovery = _object_from_llm(db, admin, result)
        recipe.result_object_id = obj.id
        recipe.failed = False
        recipe.failure_reason = None
    else:
        recipe.result_object_id = None
        recipe.failed = True
        recipe.failure_reason = result.failure_reason
    recipe.llm_raw_response = timed.raw
    recipe.llm_latency_ms = timed.latency_ms
    _recipe_cache_set(recipe)
    _audit(
        db,
        admin,
        "regenerate_recipe",
        f"recipe:{recipe.id}",
        {"before": before, "after": {"failed": recipe.failed, "result_object_id": recipe.result_object_id}},
    )
    db.commit()
    recipe, ingredient_a, ingredient_b, result_obj = _get_recipe_joined(db, recipe_id)
    return AdminRegenerateRecipeResponse(
        recipe=_recipe_out(recipe, ingredient_a, ingredient_b, result_obj),
        first_discovery=first_discovery,
    )
