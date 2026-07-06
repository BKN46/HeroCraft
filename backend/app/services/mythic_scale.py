from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from typing import Mapping

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import AdminAudit, GameObject


MYTHIC_SCALE_PROMOTION_ACTION = "promote_mythic_scale_creature_background"

MYTHIC_SCALE_DOMAINS = (
    "多元宇宙",
    "宇宙",
    "时空",
    "时间线",
    "维度",
    "法则",
    "因果律",
    "规则",
    "因果",
    "命运",
    "天命",
    "轮回",
    "创世",
    "灭世",
    "开天",
    "本源",
    "万界",
    "诸界",
)

BROAD_MYTHIC_SCALE_DOMAINS = (
    "天地",
    "世界",
)

MYTHIC_SCALE_ACTIONS = (
    "掌控",
    "掌握",
    "操控",
    "执掌",
    "主宰",
    "统御",
    "支配",
    "重塑",
    "重构",
    "创造",
    "创生",
    "毁灭",
    "湮灭",
    "逆转",
    "改写",
    "修改",
    "废除",
    "斩断",
    "凌驾",
    "超越",
)

BROAD_DOMAIN_ACTIONS = (
    "主宰",
    "统御",
    "支配",
    "重塑",
    "重构",
    "创造",
    "创生",
    "毁灭",
    "湮灭",
    "逆转",
    "改写",
    "修改",
    "废除",
    "斩断",
    "凌驾",
    "超越",
)

MYTHIC_SCALE_ABSOLUTES = (
    "一切",
    "所有",
    "任何",
    "绝对",
    "无限",
    "无上",
    "无所不能",
    "全能",
    "万物",
    "万界",
    "诸界",
    "不可违抗",
    "无条件",
    "任意",
    "随意",
    "万劫不侵",
)

MYTHIC_SCALE_DIRECT_PHRASES = (
    "无所不能",
    "万物之源",
    "众神之上",
    "开天辟地",
    "创世神",
    "灭世神",
    "造物主",
    "造物神",
    "宇宙本源",
    "宇宙终极",
    "创灭法则",
    "意志即法则",
    "存在即法则",
)

OBJECT_MYTHIC_SCALE_FIELDS = ("name", "description", "character_summary", "specialty")


@dataclass(frozen=True)
class MythicScaleFinding:
    field: str
    reason: str
    domain_terms: list[str]
    action_terms: list[str]
    absolute_terms: list[str]
    direct_terms: list[str]
    excerpt: str

    def to_dict(self) -> dict:
        return asdict(self)


def _present_terms(text: str, terms: tuple[str, ...]) -> list[str]:
    return [term for term in terms if term in text]


def _close_forward(text: str, left: str, right: str, max_gap: int = 12) -> bool:
    start = 0
    while True:
        left_index = text.find(left, start)
        if left_index < 0:
            return False
        search_start = left_index + len(left)
        search_end = min(len(text), search_start + max_gap + len(right))
        right_index = text.find(right, search_start, search_end)
        if right_index >= 0:
            between = text[search_start:right_index]
            if not any(separator in between for separator in ("，", "。", "；", "、", "与", "和", "及", "或")):
                return True
        start = search_start


def _domain_before_action(text: str, domain: str, action: str, max_gap: int = 10) -> bool:
    start = 0
    markers = ("级", "尺度", "层面", "权能", "之力", "本源", "法则", "律", "秩序")
    while True:
        domain_index = text.find(domain, start)
        if domain_index < 0:
            return False
        search_start = domain_index + len(domain)
        search_end = min(len(text), search_start + max_gap + len(action))
        action_index = text.find(action, search_start, search_end)
        if action_index >= 0:
            between = text[search_start:action_index]
            if any(marker in between for marker in markers) and not any(separator in between for separator in ("，", "。", "；")):
                return True
        start = search_start


def _terms_with_close_relation(text: str, domains: tuple[str, ...], actions: tuple[str, ...]) -> tuple[list[str], list[str], list[str]]:
    matched_domains: list[str] = []
    matched_actions: list[str] = []
    matched_absolutes: list[str] = []
    for action in actions:
        for domain in domains:
            if _close_forward(text, action, domain) or _domain_before_action(text, domain, action):
                if domain not in matched_domains:
                    matched_domains.append(domain)
                if action not in matched_actions:
                    matched_actions.append(action)
    for absolute in MYTHIC_SCALE_ABSOLUTES:
        for domain in domains:
            if _close_forward(text, absolute, domain, max_gap=10):
                if domain not in matched_domains:
                    matched_domains.append(domain)
                if absolute not in matched_absolutes:
                    matched_absolutes.append(absolute)
    return matched_domains, matched_actions, matched_absolutes


def _excerpt(text: str, max_length: int = 120) -> str:
    normalized = " ".join(text.split())
    return normalized[:max_length]


def find_mythic_scale_text(fields: Mapping[str, str | None]) -> MythicScaleFinding | None:
    for field, value in fields.items():
        text = str(value or "").strip()
        if not text:
            continue
        direct_terms = _present_terms(text, MYTHIC_SCALE_DIRECT_PHRASES)
        if direct_terms:
            return MythicScaleFinding(
                field=field,
                reason="命中神话级尺度直接短语",
                domain_terms=[],
                action_terms=[],
                absolute_terms=[],
                direct_terms=direct_terms,
                excerpt=_excerpt(text),
            )
        domain_terms, action_terms, absolute_terms = _terms_with_close_relation(
            text,
            MYTHIC_SCALE_DOMAINS,
            MYTHIC_SCALE_ACTIONS,
        )
        broad_domains, broad_actions, broad_absolutes = _terms_with_close_relation(
            text,
            BROAD_MYTHIC_SCALE_DOMAINS,
            BROAD_DOMAIN_ACTIONS,
        )
        domain_terms = [*domain_terms, *[term for term in broad_domains if term not in domain_terms]]
        action_terms = [*action_terms, *[term for term in broad_actions if term not in action_terms]]
        absolute_terms = [*absolute_terms, *[term for term in broad_absolutes if term not in absolute_terms]]
        if domain_terms and (action_terms or absolute_terms):
            return MythicScaleFinding(
                field=field,
                reason="命中神话级尺度域与强度表达",
                domain_terms=domain_terms,
                action_terms=action_terms,
                absolute_terms=absolute_terms,
                direct_terms=[],
                excerpt=_excerpt(text),
            )
    return None


def is_mythic_scale_creature_text(fields: Mapping[str, str | None]) -> bool:
    return find_mythic_scale_text(fields) is not None


def mythic_scale_fields_from_object(obj: GameObject) -> dict[str, str | None]:
    return {field: getattr(obj, field, None) for field in OBJECT_MYTHIC_SCALE_FIELDS}


def find_mythic_scale_for_object(obj: GameObject) -> MythicScaleFinding | None:
    if obj.type != "creature":
        return None
    return find_mythic_scale_text(mythic_scale_fields_from_object(obj))


def load_mythic_scale_fantasy_creatures(
    db: Session,
    *,
    limit: int | None = None,
    offset: int = 0,
) -> list[tuple[GameObject, MythicScaleFinding]]:
    objects = db.scalars(
        select(GameObject)
        .where(
            GameObject.is_banned.is_(False),
            GameObject.type == "creature",
            GameObject.background == "幻想",
        )
        .order_by(GameObject.id.asc())
    ).all()
    matches: list[tuple[GameObject, MythicScaleFinding]] = []
    for obj in objects:
        finding = find_mythic_scale_for_object(obj)
        if finding is not None:
            matches.append((obj, finding))
    start = max(0, offset)
    if limit is None:
        return matches[start:]
    return matches[start : start + max(0, limit)]


def promote_mythic_scale_creature(db: Session, obj: GameObject, finding: MythicScaleFinding) -> dict:
    old_background = obj.background
    obj.background = "神话"
    detail = {
        "object_id": obj.id,
        "name": obj.name,
        "type": obj.type,
        "old_background": old_background,
        "new_background": obj.background,
        "reason": "幻想生物命中神话级尺度规则，归入神话池。",
        "finding": finding.to_dict(),
    }
    db.add(
        AdminAudit(
            admin_user_id=None,
            action=MYTHIC_SCALE_PROMOTION_ACTION,
            target=f"object:{obj.id}",
            detail_json=json.dumps(detail, ensure_ascii=False, sort_keys=True),
        )
    )
    return detail
