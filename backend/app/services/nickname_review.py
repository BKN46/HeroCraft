from __future__ import annotations

import json
import secrets
from dataclasses import asdict, dataclass
from typing import Literal

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..models import AdminAudit, DailyContestSubmission, GameObject, LeaderboardCache, SceneLeaderboardCache, User
from .language import contains_china_sensitive_political_content, contains_disallowed_adult_content

NicknameReviewCategory = Literal["adult", "china_sensitive_politics"]
NICKNAME_REVIEW_ERROR = "昵称包含不适合展示的内容，请更换昵称"
NICKNAME_LENGTH_ERROR = "昵称长度需为 2-40 个字符"
TOOL_AUDIT_ACTION = "moderate_nickname_tool"


@dataclass(frozen=True)
class NicknameReviewDecision:
    user_id: int
    old_nickname: str
    categories: list[NicknameReviewCategory]
    reason: str
    source: str = "rule"


@dataclass(frozen=True)
class NicknameCleanupStats:
    objects_first_discoverer_updated: int = 0
    daily_submissions_updated: int = 0
    leaderboard_caches_cleared: int = 0
    scene_leaderboard_caches_cleared: int = 0


def nickname_review_categories(nickname: str | None) -> list[NicknameReviewCategory]:
    value = (nickname or "").strip()
    categories: list[NicknameReviewCategory] = []
    if contains_disallowed_adult_content(value):
        categories.append("adult")
    if contains_china_sensitive_political_content(value):
        categories.append("china_sensitive_politics")
    return categories


def validate_player_nickname(nickname: str) -> str:
    normalized = nickname.strip()
    if not 2 <= len(normalized) <= 40:
        raise ValueError(NICKNAME_LENGTH_ERROR)
    if nickname_review_categories(normalized):
        raise ValueError(NICKNAME_REVIEW_ERROR)
    return normalized


def review_user_nickname(user: User) -> NicknameReviewDecision | None:
    categories = nickname_review_categories(user.nickname)
    if not categories:
        return None
    reason = "昵称审查命中：" + "、".join(_category_label(category) for category in categories)
    return NicknameReviewDecision(
        user_id=user.id,
        old_nickname=user.nickname,
        categories=categories,
        reason=reason,
    )


def is_nickname_available(
    db: Session,
    nickname: str,
    *,
    user_id: int | None = None,
    reserved: set[str] | None = None,
) -> bool:
    if reserved and nickname in reserved:
        return False
    query = select(User).where(User.nickname == nickname)
    if user_id is not None:
        query = query.where(User.id != user_id)
    return db.scalar(query) is None


def generate_safe_nickname(
    db: Session,
    *,
    user_id: int | None = None,
    reserved: set[str] | None = None,
) -> str:
    for _ in range(1000):
        candidate = f"玩家{secrets.randbelow(100_000_000):08d}"
        if nickname_review_categories(candidate):
            continue
        if is_nickname_available(db, candidate, user_id=user_id, reserved=reserved):
            return candidate

    fallback_base = f"玩家{user_id or secrets.randbelow(100_000_000):08d}"[:36].rstrip()
    for suffix in range(1, 10000):
        candidate = f"{fallback_base}-{suffix}"
        if len(candidate) > 40:
            candidate = f"{fallback_base[: 39 - len(str(suffix))]}-{suffix}"
        if nickname_review_categories(candidate):
            continue
        if is_nickname_available(db, candidate, user_id=user_id, reserved=reserved):
            return candidate
    raise RuntimeError("could not generate a safe unique nickname")


def sync_public_nickname_snapshots(
    db: Session,
    *,
    user_id: int,
    nickname: str,
) -> NicknameCleanupStats:
    objects_updated = (
        db.execute(
            update(GameObject)
            .where(GameObject.first_discoverer_id == user_id)
            .values(first_discoverer_nickname=nickname)
        ).rowcount
        or 0
    )
    submissions_updated = (
        db.execute(
            update(DailyContestSubmission)
            .where(DailyContestSubmission.user_id == user_id)
            .values(user_nickname=nickname)
        ).rowcount
        or 0
    )
    leaderboard_caches = db.scalars(select(LeaderboardCache)).all()
    scene_leaderboard_caches = db.scalars(select(SceneLeaderboardCache)).all()
    for cache in (*leaderboard_caches, *scene_leaderboard_caches):
        db.delete(cache)

    return NicknameCleanupStats(
        objects_first_discoverer_updated=int(objects_updated),
        daily_submissions_updated=int(submissions_updated),
        leaderboard_caches_cleared=len(leaderboard_caches),
        scene_leaderboard_caches_cleared=len(scene_leaderboard_caches),
    )


def apply_nickname_review_decision(
    db: Session,
    user: User,
    decision: NicknameReviewDecision,
    *,
    new_nickname: str,
    audit_admin_user_id: int | None = None,
) -> NicknameCleanupStats:
    safe_nickname = validate_player_nickname(new_nickname)
    old_nickname = user.nickname
    user.nickname = safe_nickname
    stats = sync_public_nickname_snapshots(
        db,
        user_id=user.id,
        nickname=safe_nickname,
    )
    db.add(
        AdminAudit(
            admin_user_id=audit_admin_user_id,
            action=TOOL_AUDIT_ACTION,
            target=f"user:{user.id}",
            detail_json=json.dumps(
                {
                    "user_id": user.id,
                    "login": user.login,
                    "old_nickname": old_nickname,
                    "new_nickname": safe_nickname,
                    "decision": asdict(decision),
                    "cleanup": asdict(stats),
                },
                ensure_ascii=False,
                sort_keys=True,
            ),
        )
    )
    return stats


def _category_label(category: NicknameReviewCategory) -> str:
    if category == "adult":
        return "色情或性化内容"
    if category == "china_sensitive_politics":
        return "中国政治敏感内容"
    return category
