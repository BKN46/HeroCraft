from __future__ import annotations

import json
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from threading import Lock
from typing import Iterator

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import AdminAudit, CustomBattleScene, Loadout, SceneLeaderboardCache, User, utcnow
from .language import (
    normalize_emoji_text,
    validate_display_text,
    validate_no_china_sensitive_political_content,
    validate_no_disallowed_adult_content,
)
from .llm import LLMCustomSceneReviewResult
from .scenes import custom_scene_external_id, scene_heat_counts


CUSTOM_SCENE_CREATION_COST = 5000
CUSTOM_SCENE_EDIT_COOLDOWN = timedelta(days=7)
CUSTOM_SCENE_DESCRIPTION_EDIT_WINDOW = timedelta(hours=24)
CUSTOM_SCENE_ACTIVE = "active"
CUSTOM_SCENE_ARCHIVED = "archived"
CUSTOM_SCENE_ADMIN_DISABLED = "admin_disabled"

_creator_locks: dict[int, Lock] = {}
_creator_locks_guard = Lock()


@contextmanager
def _creator_lock(user_id: int) -> Iterator[None]:
    with _creator_locks_guard:
        lock = _creator_locks.setdefault(user_id, Lock())
    lock.acquire()
    try:
        yield
    finally:
        lock.release()


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def next_edit_at(scene: CustomBattleScene) -> datetime:
    return _aware(scene.last_published_at) + CUSTOM_SCENE_EDIT_COOLDOWN


def description_edit_window_ends_at(scene: CustomBattleScene) -> datetime:
    return _aware(scene.created_at) + CUSTOM_SCENE_DESCRIPTION_EDIT_WINDOW


def in_description_edit_window(scene: CustomBattleScene, *, now: datetime | None = None) -> bool:
    return _aware(now or utcnow()) < description_edit_window_ends_at(scene)


def ensure_custom_scene_edit_allowed(
    scene: CustomBattleScene,
    *,
    icon: str,
    title: str,
    now: datetime | None = None,
) -> None:
    if scene.status == CUSTOM_SCENE_ADMIN_DISABLED:
        raise HTTPException(status_code=403, detail="管理员下架的场景不能由创建者修改")
    if scene.status != CUSTOM_SCENE_ACTIVE:
        raise HTTPException(status_code=409, detail="请先恢复场景再进行修改")
    current = _aware(now or utcnow())
    if current >= next_edit_at(scene):
        return
    if in_description_edit_window(scene, now=current):
        if icon == scene.icon and title == scene.title:
            return
        raise HTTPException(status_code=429, detail="创建后 24 小时内可随时修改场景描述；标题和图标仍需等待 7 天冷却")
    raise HTTPException(status_code=429, detail=f"每 7 天只能修改一次，下次可修改时间为 {next_edit_at(scene).isoformat()}")


def normalize_custom_scene_submission(icon: str, title: str, description: str) -> tuple[str, str, str]:
    try:
        normalized_icon = normalize_emoji_text(icon, max_clusters=1)
        normalized_title = validate_display_text(title, "title", required=True) or ""
        normalized_description = validate_display_text(description, "description", required=True) or ""
        for field, value in (("title", normalized_title), ("description", normalized_description)):
            validate_no_disallowed_adult_content(value, field)
            validate_no_china_sensitive_political_content(value, field)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="场景内容包含无效字符或禁止内容") from exc
    if not any(0x2600 <= ord(char) <= 0x27BF or 0x1F000 <= ord(char) <= 0x1FAFF for char in normalized_icon):
        raise HTTPException(status_code=400, detail="场景图标必须包含一个 emoji")
    if not 2 <= len(normalized_title) <= 40:
        raise HTTPException(status_code=400, detail="场景标题需为 2 到 40 个字符")
    if not 20 <= len(normalized_description) <= 300:
        raise HTTPException(status_code=400, detail="场景描述需为 20 到 300 个字符")
    return normalized_icon, normalized_title, normalized_description


def _audit(db: Session, actor: User, action: str, scene: CustomBattleScene, detail: dict) -> None:
    db.add(
        AdminAudit(
            admin_user_id=actor.id,
            action=action,
            target=custom_scene_external_id(scene.id),
            detail_json=json.dumps(detail, ensure_ascii=False, default=str),
        )
    )


def custom_scene_manage_payload(
    scene: CustomBattleScene,
    creator_nickname: str,
    *,
    heat: int = 0,
) -> dict:
    now = utcnow()
    next_at = next_edit_at(scene)
    description_window_ends_at = description_edit_window_ends_at(scene)
    in_description_window = now < description_window_ends_at
    return {
        "id": custom_scene_external_id(scene.id),
        "icon": scene.icon,
        "title": scene.title,
        "description": scene.description,
        "kind": "strict",
        "source": "custom",
        "creator_user_id": scene.creator_user_id,
        "creator_nickname": creator_nickname,
        "heat": heat,
        "revision": scene.revision,
        "status": scene.status,
        "review_reason": scene.review_reason,
        "next_edit_at": next_at,
        "description_edit_window_ends_at": description_window_ends_at,
        "in_description_edit_window": in_description_window,
        "can_edit": scene.status == CUSTOM_SCENE_ACTIVE and (in_description_window or now >= next_at),
        "can_restore": scene.status == CUSTOM_SCENE_ARCHIVED and now >= next_at,
        "admin_disabled_reason": scene.admin_disabled_reason,
        "created_at": scene.created_at,
        "updated_at": scene.updated_at,
    }


def list_owned_custom_scenes(db: Session, user: User) -> list[dict]:
    heat = scene_heat_counts(db)
    rows = db.scalars(
        select(CustomBattleScene)
        .where(CustomBattleScene.creator_user_id == user.id)
        .order_by(CustomBattleScene.created_at.desc(), CustomBattleScene.id.desc())
    ).all()
    return [
        custom_scene_manage_payload(row, user.nickname, heat=heat.get(custom_scene_external_id(row.id), 0))
        for row in rows
    ]


def list_all_custom_scenes(db: Session) -> list[dict]:
    heat = scene_heat_counts(db)
    rows = db.execute(
        select(CustomBattleScene, User.nickname)
        .join(User, User.id == CustomBattleScene.creator_user_id)
        .order_by(CustomBattleScene.created_at.desc(), CustomBattleScene.id.desc())
    ).all()
    return [
        custom_scene_manage_payload(row, nickname, heat=heat.get(custom_scene_external_id(row.id), 0))
        for row, nickname in rows
    ]


def require_owned_custom_scene(db: Session, user: User, scene_id: int) -> CustomBattleScene:
    scene = db.scalar(
        select(CustomBattleScene).where(
            CustomBattleScene.id == scene_id,
            CustomBattleScene.creator_user_id == user.id,
        )
    )
    if scene is None:
        raise HTTPException(status_code=404, detail="自定义场景不存在")
    return scene


def create_custom_scene(
    db: Session,
    user: User,
    *,
    icon: str,
    title: str,
    description: str,
    review: LLMCustomSceneReviewResult,
    raw_response: str,
) -> CustomBattleScene:
    with _creator_lock(user.id):
        db.refresh(user)
        duplicate = db.scalar(
            select(CustomBattleScene).where(
                CustomBattleScene.creator_user_id == user.id,
                CustomBattleScene.icon == icon,
                CustomBattleScene.title == title,
                CustomBattleScene.description == description,
            )
        )
        if duplicate is not None:
            return duplicate
        if user.diamonds < CUSTOM_SCENE_CREATION_COST:
            raise HTTPException(status_code=400, detail="钻石不足，创建场景需要 5000 钻石")
        now = utcnow()
        diamonds_before = user.diamonds
        user.diamonds -= CUSTOM_SCENE_CREATION_COST
        scene = CustomBattleScene(
            creator_user_id=user.id,
            icon=icon,
            title=title,
            description=description,
            battle_background=review.battle_background,
            review_rules_json=json.dumps(review.review_rules, ensure_ascii=False),
            revision=1,
            status=CUSTOM_SCENE_ACTIVE,
            creation_cost_diamonds=CUSTOM_SCENE_CREATION_COST,
            review_reason=review.reason,
            review_raw_response=raw_response,
            ranking_started_at=now,
            last_published_at=now,
            created_at=now,
            updated_at=now,
        )
        db.add(scene)
        db.flush()
        db.add(SceneLeaderboardCache(scene_id=custom_scene_external_id(scene.id), entries_json="[]", generated_at=now))
        _audit(
            db,
            user,
            "create_custom_battle_scene",
            scene,
            {
                "cost_diamonds": CUSTOM_SCENE_CREATION_COST,
                "diamonds_before": diamonds_before,
                "diamonds_after": user.diamonds,
                "revision": 1,
            },
        )
        db.commit()
        db.refresh(scene)
        return scene


def update_custom_scene(
    db: Session,
    user: User,
    scene: CustomBattleScene,
    *,
    icon: str,
    title: str,
    description: str,
    review: LLMCustomSceneReviewResult,
    raw_response: str,
) -> CustomBattleScene:
    with _creator_lock(user.id):
        db.refresh(scene)
        now = utcnow()
        ensure_custom_scene_edit_allowed(scene, icon=icon, title=title, now=now)
        before = {"icon": scene.icon, "title": scene.title, "description": scene.description, "revision": scene.revision}
        scene.icon = icon
        scene.title = title
        scene.description = description
        scene.battle_background = review.battle_background
        scene.review_rules_json = json.dumps(review.review_rules, ensure_ascii=False)
        scene.review_reason = review.reason
        scene.review_raw_response = raw_response
        scene.revision += 1
        scene.ranking_started_at = now
        scene.last_published_at = now
        scene.updated_at = now
        external_id = custom_scene_external_id(scene.id)
        for loadout in db.scalars(select(Loadout).where(Loadout.scene_id == external_id)).all():
            loadout.review_status = "stale"
            loadout.review_reason = "场景规则已更新，请重新审核并保存阵容"
            loadout.review_raw_response = None
            loadout.reviewed_at = None
        cache = db.scalar(select(SceneLeaderboardCache).where(SceneLeaderboardCache.scene_id == external_id))
        if cache is None:
            cache = SceneLeaderboardCache(scene_id=external_id)
            db.add(cache)
        cache.entries_json = "[]"
        cache.generated_at = now
        _audit(db, user, "update_custom_battle_scene", scene, {"before": before, "revision": scene.revision})
        db.commit()
        db.refresh(scene)
        return scene


def archive_custom_scene(db: Session, user: User, scene: CustomBattleScene) -> CustomBattleScene:
    if scene.status == CUSTOM_SCENE_ADMIN_DISABLED:
        raise HTTPException(status_code=403, detail="管理员下架的场景不能由创建者归档")
    if scene.status == CUSTOM_SCENE_ARCHIVED:
        return scene
    now = utcnow()
    scene.status = CUSTOM_SCENE_ARCHIVED
    scene.archived_at = now
    scene.updated_at = now
    _audit(db, user, "archive_custom_battle_scene", scene, {"revision": scene.revision, "refund": 0})
    db.commit()
    db.refresh(scene)
    return scene


def restore_custom_scene(db: Session, user: User, scene: CustomBattleScene) -> CustomBattleScene:
    if scene.status == CUSTOM_SCENE_ADMIN_DISABLED:
        raise HTTPException(status_code=403, detail="管理员下架的场景不能由创建者恢复")
    if scene.status == CUSTOM_SCENE_ACTIVE:
        return scene
    now = utcnow()
    if now < next_edit_at(scene):
        raise HTTPException(status_code=429, detail=f"冷却结束后才能恢复，下次可恢复时间为 {next_edit_at(scene).isoformat()}")
    scene.status = CUSTOM_SCENE_ACTIVE
    scene.archived_at = None
    scene.last_published_at = now
    scene.updated_at = now
    _audit(db, user, "restore_custom_battle_scene", scene, {"revision": scene.revision})
    db.commit()
    db.refresh(scene)
    return scene


def admin_set_custom_scene_status(
    db: Session,
    admin: User,
    scene_id: int,
    *,
    status: str,
    reason: str,
) -> CustomBattleScene:
    scene = db.get(CustomBattleScene, scene_id)
    if scene is None:
        raise HTTPException(status_code=404, detail="自定义场景不存在")
    now = utcnow()
    before = scene.status
    if status == CUSTOM_SCENE_ADMIN_DISABLED:
        scene.status = CUSTOM_SCENE_ADMIN_DISABLED
        scene.admin_disabled_at = now
        scene.admin_disabled_by_user_id = admin.id
        scene.admin_disabled_reason = reason
    elif status == CUSTOM_SCENE_ACTIVE:
        scene.status = CUSTOM_SCENE_ACTIVE
        scene.admin_disabled_at = None
        scene.admin_disabled_by_user_id = None
        scene.admin_disabled_reason = None
        scene.archived_at = None
    else:
        raise HTTPException(status_code=400, detail="不支持的场景状态")
    scene.updated_at = now
    _audit(
        db,
        admin,
        "admin_update_custom_battle_scene",
        scene,
        {"before": before, "after": scene.status, "reason": reason},
    )
    db.commit()
    db.refresh(scene)
    return scene
