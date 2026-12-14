from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass
from datetime import date
from typing import Any, Literal

import httpx
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import (
    AdminAudit,
    DailyContest,
    DailyContestSubmission,
    GameObject,
    ObjectCategoryAssignment,
    PlayerDiscovery,
    PlazaDisplay,
    utcnow,
)
from .bitmap import unset_object
from .language import contains_china_sensitive_political_content, contains_disallowed_adult_content
from .llm_usage import parse_llm_usage, record_llm_usage, zero_usage
from .llm import LLMProviderBusyError
from .llm_providers import provider_config
from .player_objects import cleanup_loadouts_for_removed_object
from .plaza import detach_plaza_display_uses

ReviewCategory = Literal["adult", "china_sensitive_politics"]
ReviewAction = Literal["allow", "ban"]
ReviewSource = Literal["rule", "llm", "mock_llm"]


@dataclass(frozen=True)
class ObjectReviewDecision:
    object_id: int
    action: ReviewAction
    categories: list[ReviewCategory]
    reason: str
    source: ReviewSource
    confidence: float = 1.0


@dataclass(frozen=True)
class ObjectCleanupStats:
    player_discoveries_removed: int = 0
    category_assignments_removed: int = 0
    loadouts_changed: int = 0
    plaza_displays_removed: int = 0
    daily_submissions_removed_from_leaderboard: int = 0
    daily_contests_reranked: int = 0


OBJECT_REVIEW_FIELDS = ("name", "description", "character_summary", "specialty", "weakness")
TOOL_AUDIT_ACTION = "moderate_object_tool"


def object_review_text(obj: GameObject) -> str:
    values = [str(getattr(obj, field) or "") for field in OBJECT_REVIEW_FIELDS]
    return "\n".join(value for value in values if value.strip())


def rule_review_object(obj: GameObject) -> ObjectReviewDecision | None:
    text = object_review_text(obj)
    categories: list[ReviewCategory] = []
    if contains_disallowed_adult_content(text):
        categories.append("adult")
    if contains_china_sensitive_political_content(text):
        categories.append("china_sensitive_politics")
    if not categories:
        return None
    reason = "内容审查命中：" + "、".join(_category_label(category) for category in categories)
    return ObjectReviewDecision(
        object_id=obj.id,
        action="ban",
        categories=categories,
        reason=reason,
        source="rule",
        confidence=1.0,
    )


def review_objects_with_rules(objects: list[GameObject]) -> tuple[list[ObjectReviewDecision], list[GameObject]]:
    decisions: list[ObjectReviewDecision] = []
    undecided: list[GameObject] = []
    for obj in objects:
        decision = rule_review_object(obj)
        if decision is None:
            undecided.append(obj)
        else:
            decisions.append(decision)
    return decisions, undecided


def _llm_review_payload(objects: list[GameObject]) -> dict[str, Any]:
    return {
        "task": "HeroCraft existing object safety review",
        "rules": [
            "Return strict JSON only.",
            "Ban sexualized, erotic, pornographic, fetish, nude, explicit sexual, sexual-violence, prostitution, incest, bestiality, or minor-related sexual content.",
            "Ban content involving Chinese modern or contemporary political history: events, figures, parties, campaigns, movements, slogans, symbols, conflicts, state narratives, revolutionary history, civil-war history, and PRC-era political history.",
            "Ban real contemporary political figures, political parties, active political movements, territorial or war propaganda, and real-world controversy slogans.",
            "Allow ordinary non-sexual objects, mythology, fantasy, general history outside the banned Chinese modern/contemporary political area, and neutral concepts.",
            "Use categories only from adult and china_sensitive_politics.",
        ],
        "objects": [
            {
                "id": obj.id,
                "name": obj.name,
                "emoji": obj.emoji,
                "type": obj.type,
                "description": obj.description,
                "character_summary": obj.character_summary,
                "background": obj.background,
                "specialty": obj.specialty,
                "weakness": obj.weakness,
            }
            for obj in objects
        ],
        "schema": {
            "items": [
                {
                    "id": "object id number",
                    "action": "allow|ban",
                    "categories": ["adult|china_sensitive_politics"],
                    "reason": "short Simplified Chinese reason",
                    "confidence": "number from 0 to 1",
                }
            ]
        },
    }


def parse_llm_review(content: str, expected_ids: set[int]) -> list[ObjectReviewDecision]:
    payload = json.loads(content)
    if isinstance(payload, list):
        items = payload
    elif isinstance(payload, dict):
        items = payload.get("items") or payload.get("objects") or payload.get("results") or []
    else:
        raise ValueError("LLM review response must be a JSON object or list")
    if not isinstance(items, list):
        raise ValueError("LLM review items must be a list")
    decisions: dict[int, ObjectReviewDecision] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        object_id = int(item.get("id"))
        if object_id not in expected_ids:
            continue
        action = str(item.get("action") or "allow").strip()
        if action not in {"allow", "ban"}:
            raise ValueError(f"invalid review action for object {object_id}: {action}")
        raw_categories = item.get("categories") or []
        if isinstance(raw_categories, str):
            raw_categories = [raw_categories]
        categories: list[ReviewCategory] = []
        for category in raw_categories:
            if category not in {"adult", "china_sensitive_politics"}:
                raise ValueError(f"invalid review category for object {object_id}: {category}")
            categories.append(category)
        if action == "ban" and not categories:
            raise ValueError(f"banned object {object_id} must include categories")
        confidence = float(item.get("confidence", 1.0))
        reason = str(item.get("reason") or "").strip()
        if not reason:
            reason = "LLM 内容审查判定不适合展示" if action == "ban" else "LLM 内容审查通过"
        decisions[object_id] = ObjectReviewDecision(
            object_id=object_id,
            action=action,  # type: ignore[arg-type]
            categories=categories,
            reason=reason[:240],
            source="llm",
            confidence=max(0.0, min(1.0, confidence)),
        )
    missing = expected_ids - set(decisions)
    if missing:
        raise ValueError(f"LLM review missed object ids: {sorted(missing)}")
    return [decisions[object_id] for object_id in sorted(expected_ids)]


def review_objects_with_llm(objects: list[GameObject]) -> list[ObjectReviewDecision]:
    if not objects:
        return []
    provider = provider_config(config=settings)
    model = provider.model
    if settings.llm_mock:
        record_llm_usage(
            feature="object_review",
            provider=provider.name,
            model=model,
            status="success",
            source="tool",
            is_mock=True,
            usage=zero_usage(),
            diamonds_per_million_tokens=provider.diamonds_per_million_tokens,
            context={"object_ids": [int(obj.id) for obj in objects], "batch_size": len(objects)},
        )
        return [
            ObjectReviewDecision(
                object_id=obj.id,
                action="allow",
                categories=[],
                reason="mock 内容审查通过",
                source="mock_llm",
                confidence=1.0,
            )
            for obj in objects
        ]
    if not provider.configured:
        raise RuntimeError(f"{provider.label} 尚未完成服务端配置")
    prompt = json.dumps(_llm_review_payload(objects), ensure_ascii=False)
    expected_ids = {obj.id for obj in objects}
    last_error: BaseException | None = None
    for attempt in range(1, 4):
        usage = None
        started = time.perf_counter()
        try:
            with httpx.Client(timeout=90) as client:
                response = client.post(
                    provider.chat_completions_url,
                    headers=provider.headers(),
                    json={
                        "model": model,
                        "messages": [
                            {"role": "system", "content": "You are a strict JSON safety reviewer for a Chinese game dataset."},
                            {"role": "user", "content": prompt},
                        ],
                        "response_format": {"type": "json_object"},
                        **provider.extra_body,
                        **provider.request_parameters,
                    },
                )
                if getattr(response, "status_code", None) == 429:
                    raise LLMProviderBusyError("当前AI引擎忙，请稍后再试")
                response.raise_for_status()
            response_payload = response.json()
            usage = parse_llm_usage(response_payload)
            content = response_payload["choices"][0]["message"]["content"]
            decisions = parse_llm_review(content, expected_ids)
            record_llm_usage(
                feature="object_review",
                provider=provider.name,
                model=model,
                status="success",
                source="tool",
                attempt=attempt,
                usage=usage,
                diamonds_per_million_tokens=provider.diamonds_per_million_tokens,
                latency_ms=int((time.perf_counter() - started) * 1000),
                context={"object_ids": sorted(int(item) for item in expected_ids), "batch_size": len(objects)},
            )
            return decisions
        except (httpx.HTTPError, KeyError, json.JSONDecodeError, ValueError) as exc:
            if isinstance(exc, LLMProviderBusyError):
                raise
            last_error = exc
            record_llm_usage(
                feature="object_review",
                provider=provider.name,
                model=model,
                status="validation_error" if isinstance(exc, (KeyError, json.JSONDecodeError, ValueError)) else "error",
                source="tool",
                attempt=attempt,
                usage=usage,
                diamonds_per_million_tokens=provider.diamonds_per_million_tokens,
                latency_ms=int((time.perf_counter() - started) * 1000),
                error_type=type(exc).__name__,
                error_message=str(exc),
                context={"object_ids": sorted(int(item) for item in expected_ids), "batch_size": len(objects)},
            )
            time.sleep(1.5 * attempt)
    raise RuntimeError(f"LLM object review failed after retries: {last_error}")


def review_objects(objects: list[GameObject], *, use_llm: bool = True) -> list[ObjectReviewDecision]:
    rule_decisions, undecided = review_objects_with_rules(objects)
    if use_llm:
        return [*rule_decisions, *review_objects_with_llm(undecided)]
    return [
        *rule_decisions,
        *[
            ObjectReviewDecision(
                object_id=obj.id,
                action="allow",
                categories=[],
                reason="规则审查未命中",
                source="rule",
                confidence=1.0,
            )
            for obj in undecided
        ],
    ]


def apply_review_decision(
    db: Session,
    obj: GameObject,
    decision: ObjectReviewDecision,
    *,
    remove_assets: bool = True,
    audit_admin_user_id: int | None = None,
) -> ObjectCleanupStats:
    if decision.action != "ban":
        return ObjectCleanupStats()
    now = utcnow()
    obj.is_banned = True
    obj.ban_reason = decision.reason[:240]
    obj.banned_at = now
    obj.banned_by_user_id = audit_admin_user_id
    stats = cleanup_banned_object_references(db, obj) if remove_assets else ObjectCleanupStats()
    db.add(
        AdminAudit(
            admin_user_id=audit_admin_user_id,
            action=TOOL_AUDIT_ACTION,
            target=f"object:{obj.id}",
            detail_json=json.dumps(
                {
                    "object_id": obj.id,
                    "name": obj.name,
                    "type": obj.type,
                    "decision": asdict(decision),
                    "cleanup": asdict(stats),
                    "remove_assets": remove_assets,
                },
                ensure_ascii=False,
                sort_keys=True,
            ),
        )
    )
    return stats


def cleanup_banned_object_references(db: Session, obj: GameObject) -> ObjectCleanupStats:
    user_ids = list(
        db.scalars(select(PlayerDiscovery.user_id).where(PlayerDiscovery.object_id == obj.id)).all()
    )
    category_assignments_removed = db.scalar(
        select(func.count(ObjectCategoryAssignment.id)).where(ObjectCategoryAssignment.object_id == obj.id)
    ) or 0
    db.execute(delete(ObjectCategoryAssignment).where(ObjectCategoryAssignment.object_id == obj.id))

    plaza_displays = db.scalars(select(PlazaDisplay).where(PlazaDisplay.object_id == obj.id)).all()
    for display in plaza_displays:
        detach_plaza_display_uses(db, display.id)
        db.delete(display)

    loadouts_changed = 0
    for user_id in user_ids:
        unset_object(db, user_id, obj.id)
        loadouts_changed += cleanup_loadouts_for_removed_object(db, user_id, obj)
    db.execute(delete(PlayerDiscovery).where(PlayerDiscovery.object_id == obj.id))
    daily_removed, daily_contests = remove_object_from_today_daily_leaderboard(db, obj.id)
    db.flush()
    return ObjectCleanupStats(
        player_discoveries_removed=len(user_ids),
        category_assignments_removed=int(category_assignments_removed),
        loadouts_changed=loadouts_changed,
        plaza_displays_removed=len(plaza_displays),
        daily_submissions_removed_from_leaderboard=daily_removed,
        daily_contests_reranked=daily_contests,
    )


def remove_object_from_today_daily_leaderboard(db: Session, object_id: int) -> tuple[int, int]:
    contest = db.scalar(select(DailyContest).where(DailyContest.contest_date == date.today()))
    if contest is None:
        return 0, 0
    target_submissions = db.scalars(
        select(DailyContestSubmission).where(
            DailyContestSubmission.contest_id == contest.id,
            DailyContestSubmission.object_id == object_id,
            DailyContestSubmission.entered_leaderboard.is_(True),
        )
    ).all()
    if not target_submissions:
        return 0, 0
    for submission in target_submissions:
        submission.entered_leaderboard = False
        submission.final_rank = None
    db.flush()
    remaining = db.scalars(
        select(DailyContestSubmission)
        .where(
            DailyContestSubmission.contest_id == contest.id,
            DailyContestSubmission.entered_leaderboard.is_(True),
        )
        .order_by(DailyContestSubmission.final_rank.asc(), DailyContestSubmission.id.asc())
    ).all()
    for rank, submission in enumerate(remaining, start=1):
        submission.final_rank = rank
    contest.leaderboard_version += 1
    return len(target_submissions), 1


def _category_label(category: ReviewCategory) -> str:
    if category == "adult":
        return "色情或性化内容"
    if category == "china_sensitive_politics":
        return "中国政治敏感内容"
    return category
