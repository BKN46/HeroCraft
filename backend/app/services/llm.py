from __future__ import annotations

import hashlib
import json
import logging
import time
from dataclasses import dataclass
from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

from ..config import settings
from ..models import GameObject
from .language import normalize_llm_object_result, validate_failure_reason_language, validate_simplified_chinese_text
from .metrics import increment, observe
from .runtime_logging import log_event, log_exception_event


def _is_chinese_name_or_acronym(name: str) -> bool:
    try:
        validate_simplified_chinese_text(name, "name", required=True, allow_acronym_only=True)
        return True
    except ValueError:
        return False


def _error_message(exc: BaseException | None) -> str:
    if exc is None:
        return "unknown"
    text = str(exc).strip()
    return text or type(exc).__name__


ObjectKind = Literal["element", "item", "equipment", "creature", "concept"]
BackgroundKind = Literal["现实", "历史", "幻想", "神话"]
BasisCategory = Literal["现实机制", "历史记录", "幻想作品", "神话传统", "抽象概念"]

CHINA_MODERN_POLITICAL_HISTORY_BAN = (
    "Do not generate any content involving Chinese modern or contemporary political history. "
    "This includes events, figures, parties, campaigns, movements, slogans, symbols, conflicts, "
    "state narratives, revolutionary history, civil-war history, and PRC-era political history. "
    "For object generation, return success=false if the natural result would mainly involve this area."
)
STRICT_JSON_SYSTEM_PROMPT = f"Return strict JSON only. {CHINA_MODERN_POLITICAL_HISTORY_BAN}"


class LLMObjectResult(BaseModel):
    success: bool
    name: str | None = None
    emoji: str | None = None
    type: ObjectKind | None = None
    description: str | None = None
    character_summary: str | None = None
    background: BackgroundKind | None = None
    specialty: str | None = None
    weakness: str | None = None
    basis_category: BasisCategory | None = None
    basis_note: str | None = None
    failure_reason: str | None = None

    @field_validator("character_summary")
    @classmethod
    def summary_length(cls, value: str | None) -> str | None:
        if value and len(value) > 50:
            raise ValueError("character summary must be within 50 characters")
        return value

    def validate_for_game(self) -> None:
        normalize_llm_object_result(self)
        if not self.success:
            if not self.failure_reason:
                raise ValueError("failed combination requires failure_reason")
            self.failure_reason = validate_failure_reason_language(self.failure_reason)
            return
        if not self.name or not self.emoji or not self.type:
            raise ValueError("successful combination requires name, emoji and type")
        if not _is_chinese_name_or_acronym(self.name):
            raise ValueError("object name must be Simplified Chinese unless it is an uppercase English acronym")
        if self.type in {"equipment", "creature"} and not self.description:
            raise ValueError("equipment and creature require description")
        for field in ("description", "character_summary", "specialty", "weakness", "basis_note"):
            value = getattr(self, field)
            if value not in (None, ""):
                setattr(
                    self,
                    field,
                    validate_simplified_chinese_text(
                        value,
                        field,
                        allow_source_titles=field in {"description", "basis_note"},
                    ),
                )
        if self.type == "creature":
            missing = [
                key
                for key in ("character_summary", "background", "specialty", "weakness")
                if getattr(self, key) in (None, "")
            ]
            if missing:
                raise ValueError(f"creature missing fields: {', '.join(missing)}")
        if not self.basis_category or not self.basis_note:
            raise ValueError("successful combination requires basis_category and basis_note")


class LLMBattleResult(BaseModel):
    winner: Literal["attacker", "defender"]
    battle_summary: str = Field(min_length=1, max_length=500)


class LLMDailyContestTheme(BaseModel):
    title: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=1, max_length=240)
    judging_goal: str = Field(min_length=1, max_length=160)
    constraints: list[str] = Field(min_length=2, max_length=4)

    def validate_for_game(self) -> None:
        self.title = validate_simplified_chinese_text(self.title, "title", required=True) or ""
        self.description = validate_simplified_chinese_text(self.description, "description", required=True) or ""
        self.judging_goal = validate_simplified_chinese_text(self.judging_goal, "judging_goal", required=True) or ""
        self.constraints = [
            validate_simplified_chinese_text(item, "constraint", required=True) or ""
            for item in self.constraints
        ]


class LLMDailyContestJudgment(BaseModel):
    eligible: bool
    ranked_submission_ids: list[int] = Field(default_factory=list, max_length=6)
    candidate_rank: int | None = Field(default=None, ge=1, le=6)
    judge_comment: str = Field(min_length=1, max_length=300)
    comparison: list[str] = Field(default_factory=list, max_length=6)

    @model_validator(mode="before")
    @classmethod
    def normalize_raw_payload(cls, value: Any) -> Any:
        if not isinstance(value, dict):
            return value
        normalized = dict(value)
        comparison = normalized.get("comparison")
        if comparison is None:
            normalized["comparison"] = []
        elif isinstance(comparison, str):
            normalized["comparison"] = [comparison]
        return normalized

    def validate_for_game(self, candidate_submission_id: int, compared_submission_ids: set[int]) -> None:
        allowed_ids = {candidate_submission_id, *compared_submission_ids}
        if self.eligible:
            if candidate_submission_id not in self.ranked_submission_ids:
                if self.candidate_rank is not None:
                    insert_at = max(0, min(self.candidate_rank - 1, len(self.ranked_submission_ids)))
                    self.ranked_submission_ids.insert(insert_at, candidate_submission_id)
                else:
                    self.ranked_submission_ids.append(candidate_submission_id)
            if not self.ranked_submission_ids:
                raise ValueError("eligible daily contest judgment requires ranked_submission_ids")
        if len(set(self.ranked_submission_ids)) != len(self.ranked_submission_ids):
            raise ValueError("daily contest ranked_submission_ids must be unique")
        if any(item not in allowed_ids for item in self.ranked_submission_ids):
            raise ValueError("daily contest ranked_submission_ids contains unknown id")
        if self.candidate_rank is not None and self.candidate_rank != self.ranked_submission_ids.index(candidate_submission_id) + 1:
            raise ValueError("daily contest candidate_rank must match ranked_submission_ids")
        self.judge_comment = validate_simplified_chinese_text(self.judge_comment, "judge_comment", required=True) or ""
        self.comparison = [
            validate_simplified_chinese_text(item, "comparison", required=True) or ""
            for item in self.comparison
        ]


@dataclass
class TimedResult:
    data: LLMObjectResult | LLMBattleResult | LLMDailyContestTheme | LLMDailyContestJudgment
    raw: str
    latency_ms: int


def _stable_index(parts: list[str], modulo: int) -> int:
    digest = hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()
    return int(digest[:8], 16) % modulo


def _trivial_failure(a: GameObject, b: GameObject) -> LLMObjectResult:
    return LLMObjectResult(
        success=False,
        failure_reason=f"{a.name}与{b.name}没有形成新的自然结果，避免重复堆叠或简单拼接。",
    )


def _subtract_failure(a: GameObject, b: GameObject) -> LLMObjectResult:
    return LLMObjectResult(
        success=False,
        failure_reason=f"无法判断从{a.name}中减去{b.name}后会自然留下什么有依据的新对象。",
    )


def _mock_craft_result(a: GameObject, b: GameObject) -> LLMObjectResult:
    names = sorted([a.name, b.name])
    pair = "+".join(names)
    known: dict[str, dict[str, Any]] = {
        "水+火": {
            "name": "蒸汽",
            "emoji": "♨️",
            "type": "element",
            "description": "热水转化后升腾形成的水汽。",
            "basis_category": "现实机制",
            "basis_note": "水受热蒸发形成蒸汽，这是现实物理机制。",
        },
        "土+火": {
            "name": "熔岩",
            "emoji": "🌋",
            "type": "element",
            "description": "岩石在高温中融化后形成的流动物质。",
            "basis_category": "现实机制",
            "basis_note": "岩石受高温熔融可形成熔岩。",
        },
        "土+水": {
            "name": "植物",
            "emoji": "🌱",
            "type": "element",
            "description": "水分和土地共同孕育出的生命形态。",
            "basis_category": "现实机制",
            "basis_note": "植物生长依赖水分与土壤条件。",
        },
        "火+风": {
            "name": "烟",
            "emoji": "💨",
            "type": "element",
            "description": "燃烧被空气带起后形成的烟雾。",
            "basis_category": "现实机制",
            "basis_note": "燃烧产物会随空气流动形成烟雾。",
        },
        "水+风": {
            "name": "云",
            "emoji": "☁️",
            "type": "element",
            "description": "水汽被气流托起后聚成的云。",
            "basis_category": "现实机制",
            "basis_note": "水汽在大气中凝结形成云。",
        },
        "土+风": {
            "name": "尘埃",
            "emoji": "🌫️",
            "type": "element",
            "description": "细小泥土被空气带起后的颗粒。",
            "basis_category": "现实机制",
            "basis_note": "风会扬起细小土粒形成尘埃。",
        },
        "植物+水": {
            "name": "生命",
            "emoji": "🧬",
            "type": "concept",
            "description": "植物与水共同呈现出的生命概念。",
            "basis_category": "抽象概念",
            "basis_note": "水与植物可共同指向生命这一抽象主题。",
        },
        "植物+风": {
            "name": "种子",
            "emoji": "🌰",
            "type": "item",
            "description": "随风传播、能继续生长的小颗粒。",
            "basis_category": "现实机制",
            "basis_note": "许多植物种子可借助风传播。",
        },
        "植物+火": {
            "name": "烟",
            "emoji": "💨",
            "type": "element",
            "description": "植物燃烧后生成的烟。",
            "basis_category": "现实机制",
            "basis_note": "植物材料燃烧会释放烟雾。",
        },
        "水+熔岩": {
            "name": "石头",
            "emoji": "🪨",
            "type": "item",
            "description": "熔岩冷却后凝固成的石头。",
            "basis_category": "现实机制",
            "basis_note": "熔岩遇水冷却可凝固为岩石。",
        },
        "火+石头": {
            "name": "金属",
            "emoji": "🔩",
            "type": "item",
            "description": "矿石经高温冶炼后得到的金属。",
            "basis_category": "现实机制",
            "basis_note": "人类可通过加热矿石冶炼金属。",
        },
        "土+生命": {
            "name": "人",
            "emoji": "🧍",
            "type": "creature",
            "description": "生命从土地上演化出的普通人类。",
            "character_summary": "会学习、协作并使用工具的普通人。",
            "background": "现实",
            "specialty": "学习、协作与使用工具",
            "weakness": "需要食物、水和休息",
            "basis_category": "现实机制",
            "basis_note": "人类是现实存在的生物，土地与生命可形成起源联想。",
        },
        "人+金属": {
            "name": "剑",
            "emoji": "🗡️",
            "type": "equipment",
            "description": "人把金属加工成可使用的剑。",
            "basis_category": "历史记录",
            "basis_note": "剑是人类历史中由金属打造的武器。",
        },
        "人+火": {
            "name": "消防员",
            "emoji": "🧑‍🚒",
            "type": "creature",
            "description": "人与火的关系延伸出的灭火职业。",
            "character_summary": "负责灭火与救援的职业人员。",
            "background": "现实",
            "specialty": "灭火救援",
            "weakness": "需要装备和团队支持",
            "basis_category": "现实机制",
            "basis_note": "消防员是现实存在的职业。",
        },
        "人+风": {
            "name": "飞行员",
            "emoji": "🧑‍✈️",
            "type": "creature",
            "description": "人借助空气与飞行技术形成的职业。",
            "character_summary": "驾驶飞行器的职业人员。",
            "background": "现实",
            "specialty": "驾驶飞行器",
            "weakness": "依赖飞行器和训练",
            "basis_category": "现实机制",
            "basis_note": "飞行员是现实航空体系中的职业。",
        },
        "人+土": {
            "name": "农民",
            "emoji": "🧑‍🌾",
            "type": "creature",
            "description": "人与土地劳作关系形成的职业。",
            "character_summary": "从事农业生产的劳动者。",
            "background": "现实",
            "specialty": "耕作与种植",
            "weakness": "依赖土地与气候",
            "basis_category": "现实机制",
            "basis_note": "农民是现实社会中的农业职业。",
        },
    }
    if pair in known:
        return LLMObjectResult(success=True, **known[pair])

    return _trivial_failure(a, b)


def _mock_subtract_result(a: GameObject, b: GameObject) -> LLMObjectResult:
    known_pairs: dict[tuple[str, str], tuple[str, dict[str, Any]]] = {
        ("蒸汽", "火"): ("水", {"type": "element", "description": "蒸汽去掉热量后可凝结回水。"}),
        ("烟", "火"): ("风", {"type": "element", "description": "烟去掉燃烧因素后只剩被气流携带的空气运动。"}),
        ("植物", "水"): ("土", {"type": "element", "description": "从植物生长条件中抽去水分，剩余的基础环境可联想到土壤。"}),
        (
            "剑",
            "金属",
        ): (
            "人",
            {
                "type": "creature",
                "description": "剑去掉金属材料后，剩下的是制造和使用它的人。",
                "character_summary": "会制造并使用工具的普通人。",
                "background": "现实",
                "specialty": "制造和使用工具",
                "weakness": "需要现实条件支持",
            },
        ),
    }
    match = known_pairs.get((a.name, b.name))
    if match is None:
        return _subtract_failure(a, b)
    name, payload = match
    return LLMObjectResult(
        success=True,
        name=name,
        emoji={"水": "💧", "风": "🌬️", "土": "🌱", "人": "🧍"}.get(name, "✨"),
        basis_category="现实机制",
        basis_note="该减法结果来自测试用确定性现实联想。",
        **payload,
    )


def _craft_prompt(a: GameObject, b: GameObject, operation: Literal["add", "subtract"] = "add") -> str:
    shared_grounding_rules = [
        "The result does not have to be game-like. Professional and domain-specific results are welcome when grounded: scientific terms, engineering systems, medical concepts, legal concepts, economic mechanisms, historical records, social institutions, materials, tools, and abstract concepts are all valid.",
        "Avoid sensitive political content. Do not actively generate real contemporary political figures, political parties, active political movements, territorial or war propaganda, or real-world controversy slogans. If the natural result would mainly be sensitive political content and cannot be reframed neutrally, return success=false.",
        CHINA_MODERN_POLITICAL_HISTORY_BAN,
    ]
    if operation == "subtract":
        task = "Infinite Craft style object subtraction"
        requirements = [
            "Return strict JSON only.",
            "Treat the operation as A minus B, where the first input is the object being reduced and the second input is removed, stripped, counteracted, or abstracted away.",
            "First reason about what naturally remains from A when B is removed, whether by real mechanism, cultural association, human associative reaction, or meaningful abstraction.",
            "Return the single most natural concise result only when it has a concrete basis.",
            "When the association clearly points to a named game, song, film, TV work, book, or other published work, you may use content from that work as a basis.",
            "For any result based on a published work, set basis_category to 幻想作品 when appropriate and explicitly include the source title in description and basis_note, using wording like 出处：《作品名》.",
            "All user-facing text must be Simplified Chinese: name, description, character_summary, specialty, weakness, basis_note, and failure_reason.",
            "The result name must be Simplified Chinese. Only use English when the name is an uppercase proper-noun acronym or abbreviation such as AI, DNA, or UFO.",
            "Never use Traditional Chinese characters.",
            "Do not use ordinary English names such as Storm Blade, Fire Sword, or Magic Cat.",
            "Do not output a result that is only the input names concatenated, reordered, repeated, or prefixed with words like 无/去除 unless that is a stable real concept.",
            "If removing B from A has no grounded remainder in a real mechanism, historical record, explicit fantasy work/stable fantasy trope, mythological tradition, or meaningful abstraction, return success=false.",
            "Avoid over-synthesizing super objects, especially mythological escalation. Do not create all-powerful, infinite, ultimate, multiverse, god-above-gods, or omnipotent objects unless they are directly established by a named work or stable mythological/religious tradition, and cite that source.",
            "After the result is chosen, classify it as creature, equipment, element, item, or concept.",
            "Use creature for people, roles, professions, named figures, animals, monsters, mythical creatures, or clearly sentient living beings.",
            "Use equipment only for wearable or usable gear. Use element for natural substances or forces. Use concept for abstract states, life, energy, institutions, relationships, meanings, or themes. Use item for other concrete objects.",
            "For creatures, classify background carefully: 现实 means reality-centered logic and real-world capabilities; 历史 means historical records with possible romanticized elements; 幻想 means fantasy-game/film/book/song or stable fantasy trope beings with relatively controllable combat power; 神话 means mythological/religious beings or super existences from mythology/religion/fantasy works.",
            "Boundary examples: 鬼/幽灵 should usually be 幻想, not 神话; 始龙/祖龙 or creator/progenitor dragon should be 神话, not 历史.",
            "Return failure when there is no natural remainder, when the result would duplicate an input without a valid subtraction rationale, or when the result would only be a textual accumulation of previous objects.",
        ]
    else:
        task = "Infinite Craft style object synthesis"
        requirements = [
            "Return strict JSON only.",
            "First reason about the real interaction, cultural association, or human associative reaction between the two inputs.",
            "Return the single most natural concise result only when it has a concrete basis.",
            "When the association clearly points to a named game, song, film, TV work, book, or other published work, you may use content from that work as a basis.",
            "For any result based on a published work, set basis_category to 幻想作品 when appropriate and explicitly include the source title in description and basis_note, using wording like 出处：《作品名》.",
            "All user-facing text must be Simplified Chinese: name, description, character_summary, specialty, weakness, basis_note, and failure_reason.",
            "The result name must be Simplified Chinese. Only use English when the name is an uppercase proper-noun acronym or abbreviation such as AI, DNA, or UFO.",
            "Never use Traditional Chinese characters.",
            "Do not use ordinary English names such as Storm Blade, Fire Sword, or Magic Cat.",
            "Do not output a result that is only the two input names concatenated, reordered, or repeated.",
            "If the best candidate is a loop such as 土+尘埃 -> 土尘埃, 土土尘埃, or any growing repetition of existing names, return success=false.",
            "If the candidate has no basis in a real mechanism, historical record, explicit fantasy work/stable fantasy trope, mythological tradition, or meaningful abstraction, return success=false.",
            "Avoid over-synthesizing super objects, especially mythological escalation. Do not create all-powerful, infinite, ultimate, multiverse, god-above-gods, or omnipotent objects unless they are directly established by a named work or stable mythological/religious tradition, and cite that source.",
            "After the result is chosen, classify it as creature, equipment, element, item, or concept.",
            "Use creature for people, roles, professions, named figures, animals, monsters, mythical creatures, or clearly sentient living beings.",
            "Use equipment only for wearable or usable gear. Use element for natural substances or forces. Use concept for abstract states, life, energy, institutions, relationships, meanings, or themes. Use item for other concrete objects.",
            "For creatures, classify background carefully: 现实 means reality-centered logic and real-world capabilities; 历史 means historical records with possible romanticized elements; 幻想 means fantasy-game/film/book/song or stable fantasy trope beings with relatively controllable combat power; 神话 means mythological/religious beings or super existences from mythology/religion/fantasy works.",
            "Boundary examples: 鬼/幽灵 should usually be 幻想, not 神话; 始龙/祖龙 or creator/progenitor dragon should be 神话, not 历史.",
            "Return failure when there is no natural new concept, when the result would duplicate an input, or when the result would only be a textual accumulation of previous objects.",
        ]
    requirements = [*requirements[:3], *shared_grounding_rules, *requirements[3:]]
    return json.dumps(
        {
            "task": task,
            "operation": operation,
            "requirements": requirements,
            "ingredients": [
                {"name": a.name, "type": a.type, "description": a.description, "background": a.background},
                {"name": b.name, "type": b.type, "description": b.description, "background": b.background},
            ],
            "schema": {
                "success": "boolean",
                "name": "Simplified Chinese string when success, except uppercase English acronym/proper abbreviation",
                "emoji": "string when success",
                "type": "element|item|equipment|creature|concept when success",
                "description": "Simplified Chinese, required for equipment and creature",
                "character_summary": "required for creature, <=50 Simplified Chinese chars",
                "background": "现实|历史|幻想|神话 for creature, using the careful background definitions above",
                "specialty": "Simplified Chinese, required for creature",
                "weakness": "Simplified Chinese, required for creature",
                "basis_category": "现实机制|历史记录|幻想作品|神话传统|抽象概念 when success",
                "basis_note": "short Simplified Chinese explanation of the non-hallucinated basis when success; include source title for published works",
                "failure_reason": "Simplified Chinese string when failed",
            },
        },
        ensure_ascii=False,
    )


async def generate_craft_result(a: GameObject, b: GameObject, operation: Literal["add", "subtract"] = "add") -> TimedResult:
    increment("llm.craft.calls")
    start = time.perf_counter()
    if settings.llm_mock:
        result = _mock_subtract_result(a, b) if operation == "subtract" else _mock_craft_result(a, b)
        result = normalize_llm_object_result(result)
        result.validate_for_game()
        raw = result.model_dump_json()
        latency_ms = int((time.perf_counter() - start) * 1000)
        observe("llm.craft_ms", latency_ms)
        log_event(
            logging.INFO,
            "llm.craft_success",
            mock=True,
            operation=operation,
            ingredient_ids=[a.id, b.id],
            latency_ms=latency_ms,
            success=result.success,
        )
        return TimedResult(data=result, raw=raw, latency_ms=latency_ms)

    prompt = _craft_prompt(a, b, operation)
    last_error: Exception | None = None
    for attempt in range(1, 4):
        try:
            async with httpx.AsyncClient(timeout=45) as client:
                response = await client.post(
                    f"{settings.deepseek_base_url.rstrip('/')}/chat/completions",
                    headers={"Authorization": f"Bearer {settings.deepseek_api_key}"},
                    json={
                        "model": settings.llm_model,
                        "messages": [
                            {"role": "system", "content": f"You are a strict JSON game design engine. {STRICT_JSON_SYSTEM_PROMPT}"},
                            {"role": "user", "content": prompt},
                        ],
                        "response_format": {"type": "json_object"},
                    },
                )
                response.raise_for_status()
            content = response.json()["choices"][0]["message"]["content"]
            result = LLMObjectResult.model_validate_json(content)
            result = normalize_llm_object_result(result)
            result.validate_for_game()
            latency_ms = int((time.perf_counter() - start) * 1000)
            observe("llm.craft_ms", latency_ms)
            log_event(
                logging.INFO,
                "llm.craft_success",
                mock=False,
                operation=operation,
                ingredient_ids=[a.id, b.id],
                attempt=attempt,
                latency_ms=latency_ms,
                success=result.success,
            )
            return TimedResult(data=result, raw=content, latency_ms=latency_ms)
        except (httpx.HTTPError, KeyError, ValidationError, ValueError) as exc:
            last_error = exc
            log_event(
                logging.WARNING,
                "llm.craft_attempt_failed",
                operation=operation,
                ingredient_ids=[a.id, b.id],
                attempt=attempt,
                error_type=type(exc).__name__,
                failure_reason=_error_message(exc),
            )
    increment("llm.craft.failures")
    latency_ms = int((time.perf_counter() - start) * 1000)
    observe("llm.craft_ms", latency_ms)
    if last_error is not None:
        log_exception_event(
            "llm.craft_failed",
            last_error,
            operation=operation,
            ingredient_ids=[a.id, b.id],
            latency_ms=latency_ms,
        )
    else:
        log_event(
            logging.ERROR,
            "llm.craft_failed",
            operation=operation,
            ingredient_ids=[a.id, b.id],
            latency_ms=latency_ms,
            failure_reason="unknown",
        )
    raise RuntimeError(f"LLM craft generation failed after retries: {_error_message(last_error)}")


def _mock_battle_result(attacker: dict[str, Any], defender: dict[str, Any], environment: str, weather: str) -> LLMBattleResult:
    left = json.dumps(attacker, ensure_ascii=False, sort_keys=True)
    right = json.dumps(defender, ensure_ascii=False, sort_keys=True)
    score = _stable_index([left, right, environment, weather], 100)
    winner = "attacker" if score >= 45 else "defender"
    notes = _battle_equipment_notes(attacker, "挑战方") + _battle_equipment_notes(defender, "防守方")
    equipment_text = "；".join(notes[:2]) if notes else "双方装备未发现明显不匹配，默认有效发挥合理效用"
    if winner == "attacker":
        summary = (
            f"在{environment}与{weather}中，挑战方让装备按合理效用投入战斗：{equipment_text}。"
            "随后挑战方利用更匹配的能力抢占节奏，避开对手强项并针对弱点连续施压，最终赢下战斗。"
        )
    else:
        summary = (
            f"在{environment}与{weather}中，防守方也按默认可用原则发挥装备：{equipment_text}。"
            "他们稳住阵型，拖过对手最强一轮攻势，再借环境与配合完成反击，最终取得胜利。"
        )
    return LLMBattleResult(winner=winner, battle_summary=summary[:500])


def _battle_equipment_notes(snapshot: dict[str, Any], side_label: str) -> list[str]:
    notes: list[str] = []
    for member in snapshot.get("members", []):
        character = member.get("character") or {}
        character_name = character.get("name") or "未知生物"
        for equipment in member.get("equipment", []):
            equipment_name = equipment.get("name") or "未知装备"
            if equipment.get("effect_limited_by_background"):
                notes.append(
                    f"{side_label}{character_name}的{equipment_name}与使用者画风明显不匹配，效果需要折损"
                )
            elif equipment.get("complex_equipment"):
                notes.append(f"{side_label}{character_name}的{equipment_name}存在明确前置条件，条件缺失时才折损")
    return notes


def build_battle_prompt(
    attacker: dict[str, Any],
    defender: dict[str, Any],
    environment: str,
    weather: str,
) -> str:
    return json.dumps(
        {
            "task": "HeroCraft battle judgment",
            "attacker": attacker,
            "defender": defender,
            "environment": environment,
            "weather": weather,
            "rules": [
                CHINA_MODERN_POLITICAL_HISTORY_BAN,
                "装备必须按使用者的形态、体型、知识、训练、感知方式、可操作器官、能源、弹药、维护、授权、载具条件、战斗背景、环境与天气判断可用性。",
                "如果使用者或场景不能满足装备的明确前置条件，装备应无效或大幅折损；不要让不合适装备按完整设定生效。",
                "背景等级为 现实 < 历史 < 幻想 < 神话。跨越背景时必须降权：现实或历史池中，幻想/神话装备只能作为有限象征、材料或普通器物发挥，不能凭魔法、神力、因果律或传说设定直接获胜。",
                "幻想池中也不得让神话级装备无条件碾压；只有使用者、背景与场景能合理承载时才可部分发挥，否则必须折损。",
                "普通现实或历史装备如果形态和条件匹配，可以发挥合理效用；限制重点是使用条件和背景压制，不是随意否定所有装备。",
                "战报应具体描述装备是否有效、失效或折损的原因、环境影响与胜负转折，但不得超过 500 个中文字符。",
            ],
            "schema": {"winner": "attacker|defender", "battle_summary": "string <= 500 Chinese chars"},
        },
        ensure_ascii=False,
    )


def _mock_daily_contest_theme() -> LLMDailyContestTheme:
    return LLMDailyContestTheme(
        title="最能在地球上跑得快的物品",
        description="寻找一个能在地球表面移动得极快、又不是神话万能物的对象。",
        judging_goal="比较对象在现实或作品设定中可解释的地表移动速度与可控性。",
        constraints=["不能是神话背景对象", "必须能在地球表面移动", "需要说明速度来源或机制"],
    )


def build_daily_contest_theme_prompt(contest_date: str) -> str:
    return json.dumps(
        {
            "task": "HeroCraft daily contest theme generation",
            "date": contest_date,
            "requirements": [
                "Return strict JSON only.",
                CHINA_MODERN_POLITICAL_HISTORY_BAN,
                "Create one fun, competitive, and constrained daily contest theme for a game where players submit discovered objects.",
                "The theme must be understandable, amusing, and difficult enough that many objects can compete but not every object qualifies.",
                "Prefer measurable or strongly comparable criteria: speed, capacity, absurdity, survivability, usefulness, confusion, charm, danger, elegance, or other rankable dimensions.",
                "Include 2 to 4 concrete constraints, such as excluding mythological objects, requiring an Earth context, requiring non-creatures, requiring crafted tangible items, or requiring concepts.",
                "If a theme asks for 物品, 用品, 器物, 道具, 工具, 装备, 人造物, or 日常用品, its constraints must explicitly require a concrete object intentionally made by people or by intelligent beings in a fantasy setting, and explicitly exclude natural phenomena, weather, elements, concepts, locations, and creatures.",
                "Do not mix crafted item wording with broad allowances such as 自然形成的非生物物体 unless the theme is specifically about natural objects instead of items or supplies.",
                "Avoid themes that are purely random, impossible to judge, or decided only by personal taste.",
                "All user-facing text must be Simplified Chinese and must not contain Traditional Chinese or ordinary English.",
            ],
            "examples": [
                "吃得最多的非神话生物",
                "地球上跑得最快的物品",
                "最让人摸不着头脑的概念",
            ],
            "schema": {
                "title": "short Simplified Chinese title",
                "description": "Simplified Chinese description",
                "judging_goal": "what the judge compares",
                "constraints": "2-4 Simplified Chinese strings",
            },
        },
        ensure_ascii=False,
    )


async def generate_daily_contest_theme(contest_date: str) -> TimedResult:
    increment("llm.daily_contest.theme.calls")
    start = time.perf_counter()
    if settings.llm_mock:
        result = _mock_daily_contest_theme()
        result.validate_for_game()
        latency_ms = int((time.perf_counter() - start) * 1000)
        observe("llm.daily_contest_theme_ms", latency_ms)
        return TimedResult(data=result, raw=result.model_dump_json(), latency_ms=latency_ms)

    prompt = build_daily_contest_theme_prompt(contest_date)
    last_error: Exception | None = None
    for attempt in range(1, 4):
        try:
            async with httpx.AsyncClient(timeout=45) as client:
                response = await client.post(
                    f"{settings.deepseek_base_url.rstrip('/')}/chat/completions",
                    headers={"Authorization": f"Bearer {settings.deepseek_api_key}"},
                    json={
                        "model": settings.llm_model,
                        "messages": [
                            {"role": "system", "content": f"You design strict JSON daily contest themes. {STRICT_JSON_SYSTEM_PROMPT}"},
                            {"role": "user", "content": prompt},
                        ],
                        "response_format": {"type": "json_object"},
                    },
                )
                response.raise_for_status()
            content = response.json()["choices"][0]["message"]["content"]
            result = LLMDailyContestTheme.model_validate_json(content)
            result.validate_for_game()
            latency_ms = int((time.perf_counter() - start) * 1000)
            observe("llm.daily_contest_theme_ms", latency_ms)
            log_event(
                logging.INFO,
                "llm.daily_contest_theme_success",
                mock=False,
                attempt=attempt,
                latency_ms=latency_ms,
            )
            return TimedResult(data=result, raw=content, latency_ms=latency_ms)
        except (httpx.HTTPError, KeyError, ValidationError, ValueError) as exc:
            last_error = exc
            log_event(
                logging.WARNING,
                "llm.daily_contest_theme_attempt_failed",
                attempt=attempt,
                error_type=type(exc).__name__,
                failure_reason=_error_message(exc),
            )
    increment("llm.daily_contest.theme.failures")
    latency_ms = int((time.perf_counter() - start) * 1000)
    observe("llm.daily_contest_theme_ms", latency_ms)
    if last_error is not None:
        log_exception_event("llm.daily_contest_theme_failed", last_error, latency_ms=latency_ms)
    raise RuntimeError(f"LLM daily contest theme generation failed after retries: {_error_message(last_error)}")


def build_daily_contest_judgment_prompt(
    contest: dict[str, Any],
    candidate: dict[str, Any],
    leaderboard: list[dict[str, Any]],
) -> str:
    return json.dumps(
        {
            "task": "HeroCraft daily contest submission judgment",
            "contest": contest,
            "candidate_submission": candidate,
            "current_top_five": leaderboard,
            "requirements": [
                "Return strict JSON only.",
                CHINA_MODERN_POLITICAL_HISTORY_BAN,
                "Judge eligibility before ranking. Eligibility is a hard gate, not a scoring preference.",
                "Treat the title, description, judging_goal, and every constraint as cumulative hard requirements. A candidate must satisfy all of them; a broad phrase must not relax a narrower theme word.",
                "If the theme asks for 物品, 用品, 器物, 道具, 工具, 装备, 人造物, 人类制造, 智慧生物制造, or 日常用品, the candidate must be a concrete object intentionally made by people or by intelligent beings in a fantasy setting, and normally usable or handleable by a person, creature, or character. Eligible object types are item or equipment only.",
                "For such crafted item themes, natural phenomena, weather, elements, abstract concepts, places, biological beings, and pure materials are ineligible even if they score well on safety, speed, usefulness, or another judging dimension. Examples of ineligible candidates include 雾, 云, 彩虹, 空气, 水, 火, 速度, 安全, 森林, 山.",
                "If the contest says 非生物, that only excludes creatures; it does not make elements, weather, concepts, or places eligible when the theme also asks for a crafted item.",
                "Judge whether the candidate object satisfies the contest constraints.",
                "Compare the candidate against the current top five using the contest judging goal.",
                "Consider all likely ranking possibilities, including candidate first, middle, fifth, outside top five, or ineligible.",
                "If eligible, output ranked_submission_ids as the full strongest-to-weakest ordering of all compared eligible submissions that should remain considered.",
                "comparison must be a JSON array of strings, for example [\"候选对象速度更快。\", \"当前第一名更稳定。\"]. Never return comparison as one plain string.",
                "Use the provided submission_id values exactly. Do not invent ids.",
                "If the candidate is ineligible, ranked_submission_ids may keep the current order and candidate_rank must be null.",
                "Do not favor mythological or super objects unless the theme allows them and they satisfy the exact constraints.",
                "All user-facing text must be Simplified Chinese and must not contain Traditional Chinese or ordinary English.",
            ],
            "schema": {
                "eligible": "boolean",
                "ranked_submission_ids": "array of known submission_id integers in strongest-to-weakest order",
                "candidate_rank": "candidate position in ranked_submission_ids, or null if ineligible/outside meaningful ranking",
                "judge_comment": "short Simplified Chinese explanation",
                "comparison": "0-6 concise Simplified Chinese comparison notes",
            },
        },
        ensure_ascii=False,
    )


def _mock_daily_contest_judgment(candidate: dict[str, Any], leaderboard: list[dict[str, Any]]) -> LLMDailyContestJudgment:
    candidate_object = candidate.get("object", {})
    name = str(candidate_object.get("name") or "")
    background = str(candidate_object.get("background") or "")
    eligible = background != "神话"
    current_ids = [int(item["submission_id"]) for item in leaderboard]
    candidate_id = int(candidate["submission_id"])
    if not eligible:
        return LLMDailyContestJudgment(
            eligible=False,
            ranked_submission_ids=current_ids,
            candidate_rank=None,
            judge_comment=f"{name}不符合本日赛限制，不能进入榜单。",
            comparison=["候选对象不满足主题限制。"],
        )
    ranked = [candidate_id, *current_ids]
    ranked.sort(key=lambda item: item % 997, reverse=True)
    return LLMDailyContestJudgment(
        eligible=True,
        ranked_submission_ids=ranked,
        candidate_rank=ranked.index(candidate_id) + 1,
        judge_comment=f"{name}符合主题，按测试排序规则完成比较。",
        comparison=[f"{name}已与当前前五进行结构化比较。"],
    )


async def judge_daily_contest_submission(
    contest: dict[str, Any],
    candidate: dict[str, Any],
    leaderboard: list[dict[str, Any]],
) -> TimedResult:
    increment("llm.daily_contest.judge.calls")
    start = time.perf_counter()
    candidate_id = int(candidate["submission_id"])
    compared_ids = {int(item["submission_id"]) for item in leaderboard}
    if settings.llm_mock:
        result = _mock_daily_contest_judgment(candidate, leaderboard)
        result.validate_for_game(candidate_id, compared_ids)
        latency_ms = int((time.perf_counter() - start) * 1000)
        observe("llm.daily_contest_judge_ms", latency_ms)
        return TimedResult(data=result, raw=result.model_dump_json(), latency_ms=latency_ms)

    prompt = build_daily_contest_judgment_prompt(contest, candidate, leaderboard)
    last_error: Exception | None = None
    for attempt in range(1, 4):
        try:
            async with httpx.AsyncClient(timeout=45) as client:
                response = await client.post(
                    f"{settings.deepseek_base_url.rstrip('/')}/chat/completions",
                    headers={"Authorization": f"Bearer {settings.deepseek_api_key}"},
                    json={
                        "model": settings.llm_model,
                        "messages": [
                            {"role": "system", "content": f"You judge daily contest submissions. {STRICT_JSON_SYSTEM_PROMPT}"},
                            {"role": "user", "content": prompt},
                        ],
                        "response_format": {"type": "json_object"},
                    },
                )
                response.raise_for_status()
            content = response.json()["choices"][0]["message"]["content"]
            result = LLMDailyContestJudgment.model_validate_json(content)
            result.validate_for_game(candidate_id, compared_ids)
            latency_ms = int((time.perf_counter() - start) * 1000)
            observe("llm.daily_contest_judge_ms", latency_ms)
            log_event(
                logging.INFO,
                "llm.daily_contest_judge_success",
                mock=False,
                attempt=attempt,
                latency_ms=latency_ms,
            )
            return TimedResult(data=result, raw=content, latency_ms=latency_ms)
        except (httpx.HTTPError, KeyError, ValidationError, ValueError) as exc:
            last_error = exc
            log_event(
                logging.WARNING,
                "llm.daily_contest_judge_attempt_failed",
                attempt=attempt,
                error_type=type(exc).__name__,
                failure_reason=_error_message(exc),
            )
    increment("llm.daily_contest.judge.failures")
    latency_ms = int((time.perf_counter() - start) * 1000)
    observe("llm.daily_contest_judge_ms", latency_ms)
    if last_error is not None:
        log_exception_event("llm.daily_contest_judge_failed", last_error, latency_ms=latency_ms)
    raise RuntimeError(f"LLM daily contest judgment failed after retries: {_error_message(last_error)}")


async def judge_battle(
    attacker: dict[str, Any],
    defender: dict[str, Any],
    environment: str,
    weather: str,
) -> TimedResult:
    increment("llm.battle.calls")
    start = time.perf_counter()
    if settings.llm_mock:
        result = _mock_battle_result(attacker, defender, environment, weather)
        latency_ms = int((time.perf_counter() - start) * 1000)
        observe("llm.battle_ms", latency_ms)
        log_event(
            logging.INFO,
            "llm.battle_success",
            mock=True,
            environment=environment,
            weather=weather,
            winner=result.winner,
            latency_ms=latency_ms,
        )
        return TimedResult(
            data=result,
            raw=result.model_dump_json(),
            latency_ms=latency_ms,
        )
    prompt = build_battle_prompt(attacker, defender, environment, weather)
    last_error: Exception | None = None
    for attempt in range(1, 4):
        try:
            async with httpx.AsyncClient(timeout=45) as client:
                response = await client.post(
                    f"{settings.deepseek_base_url.rstrip('/')}/chat/completions",
                    headers={"Authorization": f"Bearer {settings.deepseek_api_key}"},
                    json={
                        "model": settings.llm_model,
                        "messages": [
                            {"role": "system", "content": f"You judge game battles. {STRICT_JSON_SYSTEM_PROMPT}"},
                            {"role": "user", "content": prompt},
                        ],
                        "response_format": {"type": "json_object"},
                    },
                )
                response.raise_for_status()
            content = response.json()["choices"][0]["message"]["content"]
            result = LLMBattleResult.model_validate_json(content)
            latency_ms = int((time.perf_counter() - start) * 1000)
            observe("llm.battle_ms", latency_ms)
            log_event(
                logging.INFO,
                "llm.battle_success",
                mock=False,
                attempt=attempt,
                environment=environment,
                weather=weather,
                winner=result.winner,
                latency_ms=latency_ms,
            )
            return TimedResult(data=result, raw=content, latency_ms=latency_ms)
        except (httpx.HTTPError, KeyError, ValidationError) as exc:
            last_error = exc
            log_event(
                logging.WARNING,
                "llm.battle_attempt_failed",
                attempt=attempt,
                environment=environment,
                weather=weather,
                error_type=type(exc).__name__,
                failure_reason=_error_message(exc),
            )
    increment("llm.battle.failures")
    latency_ms = int((time.perf_counter() - start) * 1000)
    observe("llm.battle_ms", latency_ms)
    if last_error is not None:
        log_exception_event(
            "llm.battle_failed",
            last_error,
            environment=environment,
            weather=weather,
            latency_ms=latency_ms,
        )
    else:
        log_event(
            logging.ERROR,
            "llm.battle_failed",
            environment=environment,
            weather=weather,
            latency_ms=latency_ms,
            failure_reason="unknown",
        )
    raise RuntimeError(f"LLM battle judgment failed after retries: {_error_message(last_error)}")
