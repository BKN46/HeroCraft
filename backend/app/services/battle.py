from __future__ import annotations

import asyncio
import copy
import json
import logging
import random
from contextlib import asynccontextmanager
from datetime import date, timedelta
from typing import Any

from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import release_connection
from ..models import AdminAudit, Battle, GameObject, Loadout, Message, User, utcnow
from ..schemas import BattleMode
from .bitmap import bitmap_difference_ids, ensure_bitmap, has_object
from .equipment_enrichment import (
    apply_equipment_enrichment_result,
    load_equipment_for_enrichment,
    loadout_equipment_for_enrichment,
)
from .backgrounds import (
    BACKGROUND_BY_LEVEL,
    BACKGROUND_LEVELS,
    BATTLE_BACKGROUND_CORRECTION_ACTION,
    EQUIPMENT_PREREQUISITE_KEYWORDS,
    LARGE_SYSTEM_EQUIPMENT_KEYWORDS,
    RANKED_BACKGROUNDS,
    ULTIMATE_EQUIPMENT_KEYWORDS,
    infer_creature_background,
    infer_equipment_background,
    object_text,
)
from .llm import (
    LLMBattleResult,
    LLMEquipmentEnrichmentResult,
    generate_equipment_enrichment,
    judge_battle,
    llm_failure_public_message,
)
from .llm_providers import DEFAULT_DIAMONDS_PER_MILLION_TOKENS, provider_config
from .llm_usage import (
    current_request_id,
    diamond_numerator_for_request,
    total_tokens_for_request,
    usage_records_count_for_request,
)
from .metrics import increment
from .object_bans import ensure_object_not_banned
from .player_objects import grant_discovery
from .runtime_logging import log_event, log_exception_event
from .scenes import BattleScene, CASUAL_SCENE_ID, battle_scene_snapshot, require_battle_scene

TROPHY_NOT_APPLICABLE = "not_applicable"
TROPHY_GRANTED = "granted"
TROPHY_NO_CANDIDATE = "no_candidate"
NO_RANKED_OPPONENT_DETAIL = "暂时没有可对战的对象了，请稍后再看"
NO_SCENE_OPPONENT_DETAIL = "暂时没有该场景的防守阵容"
FRIEND_DIAMOND_CHALLENGE_MIN_BALANCE = 100
# Kept as a compatibility alias for callers that imported the old billing constant.
DIAMOND_CHALLENGE_TOKENS_PER_DIAMOND = 100
DIAMOND_CHALLENGE_TOKENS_PER_MILLION = 1_000_000
DIAMOND_CHALLENGE_DIAMONDS_PER_MILLION = DEFAULT_DIAMONDS_PER_MILLION_TOKENS
DIAMOND_BATTLE_TOKEN_FEATURES = ("battle", "equipment_enrichment")
FRIEND_DIAMOND_CHALLENGE_BILLED_ACTION = "friend_diamond_challenge_billed"
ELO_FIELDS: dict[tuple[str, str], str] = {
    ("solo", "现实"): "solo_reality_elo",
    ("solo", "历史"): "solo_history_elo",
    ("solo", "幻想"): "solo_fantasy_elo",
    ("team", "现实"): "team_reality_elo",
    ("team", "历史"): "team_history_elo",
    ("team", "幻想"): "team_fantasy_elo",
}
LOADOUT_REVIEW_IGNORED_EQUIPMENT_KEYS = frozenset(
    {
        "background",
        "inferred_background",
        "battle_pool",
        "effect_limited_by_background",
        "effectiveness_hint",
        "effect_note",
        "usability_note",
        "requires_operator_judgment",
    }
)
battle_locks: dict[int, asyncio.Lock] = {}
battle_locks_guard = asyncio.Lock()


async def _get_battle_locks(user_ids: list[int]) -> list[asyncio.Lock]:
    async with battle_locks_guard:
        locks: list[asyncio.Lock] = []
        for user_id in sorted(set(user_ids)):
            lock = battle_locks.get(user_id)
            if lock is None:
                lock = asyncio.Lock()
                battle_locks[user_id] = lock
            locks.append(lock)
        return locks


@asynccontextmanager
async def _locked_battle_users(user_ids: list[int]):
    locks = await _get_battle_locks(user_ids)
    for lock in locks:
        await lock.acquire()
    try:
        yield
    finally:
        for lock in reversed(locks):
            lock.release()


def reset_daily_counters(user: User) -> None:
    today = date.today()
    if user.battle_chances_date != today:
        user.battle_chances = 5
        user.battle_chances_date = today
    if user.sync_count_date != today:
        user.sync_count = 0
        user.sync_count_date = today


def elo_delta(winner_elo: int, loser_elo: int, k: int = 32) -> int:
    expected = 1 / (1 + 10 ** ((loser_elo - winner_elo) / 400))
    return max(1, round(k * (1 - expected)))


def elo_score_delta(player_elo: int, opponent_elo: int, score: float, k: int = 32) -> int:
    expected = 1 / (1 + 10 ** ((opponent_elo - player_elo) / 400))
    return round(k * (score - expected))


def get_ranked_elo(user: User, mode: BattleMode | str, background_pool: str | None) -> int | None:
    field = ELO_FIELDS.get((str(mode), str(background_pool)))
    return int(getattr(user, field)) if field else None


def set_ranked_elo(user: User, mode: BattleMode | str, background_pool: str | None, value: int) -> None:
    field = ELO_FIELDS.get((str(mode), str(background_pool)))
    if field is None:
        return
    setattr(user, field, value)


def reset_user_elo(user: User) -> None:
    user.solo_elo = 1000
    user.team_elo = 1000
    for field in ELO_FIELDS.values():
        setattr(user, field, 1000)


def elo_ratings_payload(user: User) -> dict[str, dict[str, int]]:
    return {
        "solo": {
            "现实": user.solo_reality_elo,
            "历史": user.solo_history_elo,
            "幻想": user.solo_fantasy_elo,
        },
        "team": {
            "现实": user.team_reality_elo,
            "历史": user.team_history_elo,
            "幻想": user.team_fantasy_elo,
        },
    }


def _timed_result_total_tokens(timed: Any) -> int:
    usage = getattr(timed, "usage", None)
    return max(0, int(getattr(usage, "total_tokens", 0) or 0))


def _diamond_challenge_cost(
    total_tokens: int,
    diamonds_per_million_tokens: int = DIAMOND_CHALLENGE_DIAMONDS_PER_MILLION,
) -> int:
    if total_tokens <= 0:
        return 0
    numerator = total_tokens * max(0, diamonds_per_million_tokens)
    return (numerator + DIAMOND_CHALLENGE_TOKENS_PER_MILLION - 1) // DIAMOND_CHALLENGE_TOKENS_PER_MILLION


def _battle_request_total_tokens(db: Session, attacker_id: int, fallback_tokens: int) -> int:
    request_id = current_request_id()
    recorded_total = total_tokens_for_request(
        db,
        request_id=request_id,
        user_id=attacker_id,
        features=DIAMOND_BATTLE_TOKEN_FEATURES,
    )
    return recorded_total or max(0, fallback_tokens)


def _battle_request_diamond_cost(db: Session, attacker_id: int, fallback_tokens: int) -> int:
    request_id = current_request_id()
    recorded_count = usage_records_count_for_request(
        db,
        request_id=request_id,
        user_id=attacker_id,
        features=DIAMOND_BATTLE_TOKEN_FEATURES,
    )
    recorded_numerator = diamond_numerator_for_request(
        db,
        request_id=request_id,
        user_id=attacker_id,
        features=DIAMOND_BATTLE_TOKEN_FEATURES,
    )
    if recorded_count <= 0:
        recorded_numerator = max(0, fallback_tokens) * provider_config().diamonds_per_million_tokens
    if recorded_numerator <= 0:
        return 0
    return (
        recorded_numerator + DIAMOND_CHALLENGE_TOKENS_PER_MILLION - 1
    ) // DIAMOND_CHALLENGE_TOKENS_PER_MILLION


def loadout_data_to_snapshot(
    db: Session,
    mode: str,
    members_data: list[dict[str, Any]],
    battle_pool: str,
    scene: BattleScene | None = None,
) -> dict[str, Any]:
    members = []
    for member in members_data:
        character = db.get(GameObject, member["character_id"])
        if character is None:
            raise HTTPException(status_code=400, detail="阵容成员不存在，请重新保存阵容")
        ensure_object_not_banned(character, "出战")
        equipment = [db.get(GameObject, item_id) for item_id in member.get("equipment_ids", [])]
        for item in equipment:
            if item is not None:
                ensure_object_not_banned(item, "出战")
        member_snapshot = {
            "character": object_snapshot(character),
            "equipment": [equipment_snapshot(item, character, battle_pool) for item in equipment if item],
        }
        members.append(
            member_snapshot
        )
    snapshot: dict[str, Any] = {"mode": mode, "battle_pool": battle_pool, "members": members}
    if scene is not None:
        snapshot["scene"] = battle_scene_snapshot(scene)
    return snapshot


def loadout_review_snapshot(snapshot: dict[str, Any]) -> dict[str, Any]:
    review_snapshot = copy.deepcopy(snapshot)
    for member in review_snapshot.get("members", []):
        if not isinstance(member, dict):
            continue
        equipment = member.get("equipment")
        if not isinstance(equipment, list):
            continue
        for item in equipment:
            if not isinstance(item, dict):
                continue
            for key in LOADOUT_REVIEW_IGNORED_EQUIPMENT_KEYS:
                item.pop(key, None)
    return review_snapshot


def loadout_to_snapshot(db: Session, loadout: Loadout, battle_pool: str | None = None, scene: BattleScene | None = None) -> dict[str, Any]:
    data = json.loads(loadout.data_json)
    if battle_pool is None:
        battle_pool = loadout_background_pool(db, loadout)
    return loadout_data_to_snapshot(db, loadout.mode, data["members"], battle_pool, scene)


def correct_creature_background_for_battle(db: Session, obj: GameObject) -> str | None:
    inferred = infer_creature_background(obj)
    if inferred is None or inferred == obj.background:
        return None
    old_background = obj.background
    old_level = BACKGROUND_LEVELS.get(str(old_background), -1)
    new_level = BACKGROUND_LEVELS[inferred]
    if new_level <= old_level:
        return None
    obj.background = inferred
    db.add(
        AdminAudit(
            admin_user_id=None,
            action=BATTLE_BACKGROUND_CORRECTION_ACTION,
            target=f"object:{obj.id}",
            detail_json=json.dumps(
                {
                    "object_id": obj.id,
                    "name": obj.name,
                    "type": obj.type,
                    "old_background": old_background,
                    "new_background": inferred,
                    "reason": "战斗前审查发现生物背景明显低估，自动提升到更符合画风的背景池。",
                },
                ensure_ascii=False,
                sort_keys=True,
            ),
        )
    )
    log_event(
        logging.INFO,
        "battle.background_corrected",
        object_id=obj.id,
        name=obj.name,
        old_background=old_background,
        new_background=inferred,
    )
    return inferred


def prepare_battle_objects(db: Session, loadout: Loadout) -> bool:
    changed = False
    data = json.loads(loadout.data_json)
    for member in data.get("members", []):
        character = db.get(GameObject, int(member["character_id"]))
        if character is None:
            raise HTTPException(status_code=400, detail="阵容成员不存在，请重新保存阵容")
        ensure_object_not_banned(character, "出战")
        if correct_creature_background_for_battle(db, character):
            changed = True
        for equipment_id in member.get("equipment_ids", []):
            equipment = db.get(GameObject, int(equipment_id))
            if equipment is None:
                raise HTTPException(status_code=400, detail="装备不存在，请重新保存阵容")
            ensure_object_not_banned(equipment, "出战")
    return changed


def equipment_effectiveness_hint(
    inferred_background: str,
    battle_pool: str,
    limited_by_background: bool,
    complex_equipment: bool,
    text: str,
) -> str:
    battle_level = BACKGROUND_LEVELS.get(battle_pool, 0)
    equipment_level = BACKGROUND_LEVELS.get(inferred_background, 0)
    high_concept = any(keyword in text for keyword in ULTIMATE_EQUIPMENT_KEYWORDS)
    if battle_level <= BACKGROUND_LEVELS["历史"] and high_concept:
        return "invalid"
    if limited_by_background or equipment_level > battle_level:
        return "limited"
    if complex_equipment:
        return "conditional"
    return "full"


def equipment_effect_context(equipment: GameObject, character: GameObject | None, battle_pool: str) -> dict[str, Any]:
    inferred_background = infer_equipment_background(equipment)
    character_background = character.background if character and character.background in BACKGROUND_LEVELS else battle_pool
    character_level = BACKGROUND_LEVELS.get(character_background, BACKGROUND_LEVELS.get(battle_pool, 0))
    equipment_level = BACKGROUND_LEVELS.get(inferred_background, 0)
    limited_by_background = equipment_level > character_level
    equipment_name = equipment.name
    character_name = character.name if character else "未知生物"
    text = object_text(equipment)
    if limited_by_background:
        effect_note = (
            f"{equipment_name}被判定为{inferred_background}装备，明显高于{character_name}的{character_background}背景；"
            "画风差距明显，必须提示效果折损，不能按完整设定威力直接生效。"
        )
    else:
        effect_note = f"{equipment_name}与{character_name}未发现明显画风断层，默认按可发挥合理效用处理。"
    description_text = equipment.description or ""
    complex_equipment = any(keyword in text for keyword in LARGE_SYSTEM_EQUIPMENT_KEYWORDS) or any(
        keyword in description_text for keyword in EQUIPMENT_PREREQUISITE_KEYWORDS
    )
    effectiveness_hint = equipment_effectiveness_hint(
        inferred_background,
        battle_pool,
        limited_by_background,
        complex_equipment,
        text,
    )
    if effectiveness_hint == "invalid":
        usability_note = (
            f"{character_name}使用{equipment_name}存在明显画风或战场条件断层；"
            f"在{battle_pool}池中应判为 invalid 或仅作无效载荷，不能凭原设定威力、星际火力、魔法、神力或因果律取胜。"
        )
    elif limited_by_background:
        usability_note = (
            f"{character_name}使用{equipment_name}存在明显画风不匹配；"
            "应判为 limited，只能作为普通器物、象征物、笨重材料或有限效果发挥。"
        )
    elif complex_equipment:
        usability_note = (
            f"{character_name}使用{equipment_name}时存在明显前置条件；"
            "只有这些条件与场景显然不成立时，才提示无法完整发挥。"
        )
    else:
        usability_note = (
            f"{character_name}使用{equipment_name}未发现明显不匹配，默认可发挥合理效用。"
        )
    return {
        "inferred_background": inferred_background,
        "battle_pool": battle_pool,
        "effect_limited_by_background": limited_by_background,
        "effectiveness_hint": effectiveness_hint,
        "effect_note": effect_note,
        "requires_operator_judgment": limited_by_background or complex_equipment,
        "complex_equipment": complex_equipment,
        "usability_note": usability_note,
    }


def loadout_background_pool(db: Session, loadout: Loadout) -> str:
    data = json.loads(loadout.data_json)
    levels: list[int] = []
    for member in data.get("members", []):
        character = db.get(GameObject, int(member["character_id"]))
        if not character or character.type != "creature":
            raise HTTPException(status_code=400, detail="阵容成员必须是生物对象")
        ensure_object_not_banned(character, "出战")
        if character.background not in BACKGROUND_LEVELS:
            raise HTTPException(status_code=400, detail="出战生物缺少合法背景分类，请重新保存阵容")
        levels.append(BACKGROUND_LEVELS[character.background])
    if not levels:
        raise HTTPException(status_code=400, detail="请先设置出战阵容")
    return BACKGROUND_BY_LEVEL[max(levels)]


def _candidate_loadout_pool(db: Session, loadout: Loadout) -> str | None:
    try:
        return loadout_background_pool(db, loadout)
    except (HTTPException, KeyError, TypeError, ValueError, json.JSONDecodeError):
        return None


def ensure_loadout_scene_ready(loadout: Loadout, scene: BattleScene) -> None:
    if scene.kind == "strict" and loadout.review_status != "approved":
        raise HTTPException(status_code=400, detail="该场景阵容尚未通过审核，请先重新保存阵容")


def object_snapshot(obj: GameObject | None) -> dict[str, Any]:
    if obj is None:
        return {}
    return {
        "id": obj.id,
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


def equipment_snapshot(equipment: GameObject, character: GameObject | None, battle_pool: str) -> dict[str, Any]:
    snapshot = object_snapshot(equipment)
    snapshot.update(equipment_effect_context(equipment, character, battle_pool))
    return snapshot


def trophy_candidate_ids(db: Session, attacker_id: int, defender_id: int) -> list[int]:
    attacker_bitmap = ensure_bitmap(db, attacker_id)
    defender_bitmap = ensure_bitmap(db, defender_id)
    return bitmap_difference_ids(defender_bitmap.bits, attacker_bitmap.bits)


def grant_battle_trophy(
    db: Session,
    attacker: User,
    defender: User,
    battle_type: str,
    scene: BattleScene,
    attacker_won: bool,
) -> tuple[str, GameObject | None]:
    trophy_enabled = battle_type == "ranked" or (battle_type == "casual" and scene.kind == "strict")
    if not trophy_enabled or not attacker_won:
        return TROPHY_NOT_APPLICABLE, None
    candidate_ids = trophy_candidate_ids(db, attacker.id, defender.id)
    random.shuffle(candidate_ids)
    for object_id in candidate_ids:
        obj = db.get(GameObject, object_id)
        if obj is None:
            continue
        if obj.is_banned:
            continue
        if grant_discovery(db, attacker, obj, "battle_trophy", ignore_storage_limit=True):
            return TROPHY_GRANTED, obj
    return TROPHY_NO_CANDIDATE, None


def trophy_message_line(status: str, obj: GameObject | None, recipient: User, attacker: User) -> str:
    if status == TROPHY_GRANTED and obj is not None:
        if recipient.id == attacker.id:
            return f"获得战利品：{obj.emoji} {obj.name}"
        return f"挑战方获得战利品：{obj.emoji} {obj.name}；你的对象不会被移除"
    if status == TROPHY_NO_CANDIDATE:
        if recipient.id == attacker.id:
            return "对手没有你未拥有的对象，未获得战利品"
        return "挑战方没有可获得的战利品"
    return ""


def validate_loadout_data(db: Session, user: User, mode: BattleMode, members: list[dict[str, Any]]) -> None:
    expected_members = 1 if mode == "solo" else 3
    if len(members) != expected_members:
        raise HTTPException(status_code=400, detail=f"{mode} 阵容需要 {expected_members} 个生物")
    seen_characters: set[int] = set()
    for member in members:
        character_id = int(member["character_id"])
        if mode == "team" and character_id in seen_characters:
            raise HTTPException(status_code=400, detail="小队模式不能重复选择同一生物")
        seen_characters.add(character_id)
        character = db.get(GameObject, character_id)
        if not character or character.type != "creature":
            raise HTTPException(status_code=400, detail="阵容成员必须是生物对象")
        ensure_object_not_banned(character, "出战")
        if character.background not in BACKGROUND_LEVELS:
            raise HTTPException(status_code=400, detail="出战生物必须有现实、历史、幻想或神话背景")
        if not has_object(db, user.id, character_id):
            raise HTTPException(status_code=403, detail="阵容包含未发现的生物")
        equipment_ids = member.get("equipment_ids", [])
        if len(equipment_ids) > 2:
            raise HTTPException(status_code=400, detail="每个生物最多装备 2 件装备")
        for equipment_id in equipment_ids:
            equipment = db.get(GameObject, int(equipment_id))
            if not equipment or equipment.type != "equipment":
                raise HTTPException(status_code=400, detail="装备槽只能选择装备对象")
            ensure_object_not_banned(equipment, "出战")
            if not has_object(db, user.id, int(equipment_id)):
                raise HTTPException(status_code=403, detail="阵容包含未发现的装备")


def recent_ranked_opponent_ids(db: Session, user_id: int, mode: BattleMode | str, background_pool: str) -> set[int]:
    cooldown = settings.ranked_rematch_cooldown_seconds
    if cooldown <= 0:
        return set()
    cutoff = utcnow() - timedelta(seconds=cooldown)
    rows = db.execute(
        select(Battle.attacker_id, Battle.defender_id).where(
            Battle.battle_type == "ranked",
            Battle.mode == str(mode),
            Battle.background_pool == background_pool,
            Battle.created_at >= cutoff,
            or_(Battle.attacker_id == user_id, Battle.defender_id == user_id),
        )
    ).all()
    opponents: set[int] = set()
    for attacker_id, defender_id in rows:
        if attacker_id == user_id:
            opponents.add(int(defender_id))
        else:
            opponents.add(int(attacker_id))
    return opponents


def ranked_pair_in_cooldown(
    db: Session,
    attacker_id: int,
    defender_id: int,
    mode: BattleMode | str,
    background_pool: str,
) -> bool:
    return int(defender_id) in recent_ranked_opponent_ids(db, int(attacker_id), mode, background_pool)


def find_match(
    db: Session,
    user: User,
    mode: BattleMode,
    attacker_loadout: Loadout,
    *,
    scene: BattleScene | None = None,
    battle_type: str = "casual",
) -> tuple[User, Loadout]:
    scene_id = scene.id if scene is not None else getattr(attacker_loadout, "scene_id", CASUAL_SCENE_ID)
    if scene is not None and scene.kind == "strict":
        candidates = db.execute(
            select(User, Loadout)
            .join(Loadout, Loadout.user_id == User.id)
            .where(
                User.id != user.id,
                Loadout.mode == mode,
                Loadout.scene_id == scene_id,
                Loadout.review_status == "approved",
            )
        ).all()
        if not candidates:
            raise HTTPException(status_code=404, detail=NO_SCENE_OPPONENT_DETAIL)
        return random.choice(candidates)

    own_pool = loadout_background_pool(db, attacker_loadout)
    own_elo = get_ranked_elo(user, mode, own_pool) if battle_type == "ranked" else None
    all_candidates = db.execute(
        select(User, Loadout)
        .join(Loadout, Loadout.user_id == User.id)
        .where(User.id != user.id, Loadout.mode == mode, Loadout.scene_id == scene_id)
    ).all()
    same_pool_candidates = [
        (candidate, loadout)
        for candidate, loadout in all_candidates
        if _candidate_loadout_pool(db, loadout) == own_pool
    ]
    if not same_pool_candidates:
        raise HTTPException(status_code=404, detail=f"暂时没有{own_pool}池的防守阵容")
    eligible_candidates = same_pool_candidates
    if battle_type == "ranked":
        recent_opponents = recent_ranked_opponent_ids(db, int(user.id), mode, own_pool)
        eligible_candidates = [
            (candidate, loadout)
            for candidate, loadout in same_pool_candidates
            if int(candidate.id) not in recent_opponents
        ]
        if not eligible_candidates:
            raise HTTPException(status_code=404, detail=NO_RANKED_OPPONENT_DETAIL)
    if own_elo is None:
        return random.choice(eligible_candidates)
    candidates = []
    tolerance = 100
    while tolerance <= 1000 and not candidates:
        for candidate, loadout in eligible_candidates:
            candidate_elo = get_ranked_elo(candidate, mode, own_pool)
            if candidate_elo is None:
                continue
            if abs(candidate_elo - own_elo) <= tolerance:
                candidates.append((candidate, loadout))
        tolerance += 100
    return min(
        candidates or eligible_candidates,
        key=lambda row: abs((get_ranked_elo(row[0], mode, own_pool) or 1000) - own_elo),
    )


def _load_battle_participants(
    db: Session,
    attacker_id: int,
    mode: BattleMode,
    scene_id: str,
    battle_type: str,
    defender_id: int | None,
    *,
    review_objects: bool = True,
    require_battle_chance: bool = True,
) -> tuple[User, User, Loadout, Loadout, str, BattleScene]:
    scene = require_battle_scene(scene_id, db)
    attacker = db.get(User, attacker_id)
    if attacker is None:
        raise HTTPException(status_code=401, detail="登录状态已失效")
    reset_daily_counters(attacker)
    if require_battle_chance and attacker.battle_chances <= 0:
        raise HTTPException(status_code=400, detail="今日对战次数已用完")
    attacker_loadout = db.scalar(
        select(Loadout).where(Loadout.user_id == attacker.id, Loadout.mode == mode, Loadout.scene_id == scene.id)
    )
    if not attacker_loadout:
        raise HTTPException(status_code=400, detail="请先设置出战阵容")
    ensure_loadout_scene_ready(attacker_loadout, scene)
    if review_objects:
        prepare_battle_objects(db, attacker_loadout)
    attacker_pool = scene.battle_background if scene.kind == "strict" else loadout_background_pool(db, attacker_loadout)
    if defender_id is None:
        for _attempt in range(10):
            defender, defender_loadout = find_match(db, attacker, mode, attacker_loadout, scene=scene, battle_type=battle_type)
            if review_objects:
                prepare_battle_objects(db, defender_loadout)
            ensure_loadout_scene_ready(defender_loadout, scene)
            defender_pool = scene.battle_background if scene.kind == "strict" else loadout_background_pool(db, defender_loadout)
            if defender_pool == attacker_pool:
                break
        else:
            raise HTTPException(status_code=404, detail=f"暂时没有{attacker_pool}池的防守阵容")
    else:
        defender = db.get(User, defender_id)
        if defender is None:
            detail = "好友不存在" if battle_type == "friend" else "对手不存在"
            raise HTTPException(status_code=404, detail=detail)
        defender_loadout = db.scalar(
            select(Loadout).where(Loadout.user_id == defender.id, Loadout.mode == mode, Loadout.scene_id == scene.id)
        )
        if not defender_loadout:
            detail = "好友尚未设置该场景阵容" if battle_type == "friend" else "对手尚未设置该场景阵容"
            raise HTTPException(status_code=400, detail=detail)
        ensure_loadout_scene_ready(defender_loadout, scene)
        if review_objects:
            prepare_battle_objects(db, defender_loadout)
        defender_pool = scene.battle_background if scene.kind == "strict" else loadout_background_pool(db, defender_loadout)
        if defender_pool != attacker_pool:
            detail = f"双方阵容背景池不一致：{attacker_pool} vs {defender_pool}"
            raise HTTPException(status_code=400, detail=detail)
    return attacker, defender, attacker_loadout, defender_loadout, attacker_pool, scene


def _prepare_battle_judgment(
    db: Session,
    attacker_id: int,
    mode: BattleMode,
    scene_id: str,
    battle_type: str,
    defender_id: int | None,
    *,
    require_battle_chance: bool = True,
) -> tuple[User, User, str, BattleScene, dict[str, Any], dict[str, Any]]:
    attacker, defender, attacker_loadout, defender_loadout, attacker_pool, scene = _load_battle_participants(
        db,
        attacker_id,
        mode,
        scene_id,
        battle_type,
        defender_id,
        require_battle_chance=require_battle_chance,
    )
    attacker_snapshot = loadout_to_snapshot(db, attacker_loadout, attacker_pool, scene)
    defender_snapshot = loadout_to_snapshot(db, defender_loadout, attacker_pool, scene)
    return attacker, defender, attacker_pool, scene, attacker_snapshot, defender_snapshot


async def _enrich_battle_equipment_preflight(
    db: Session,
    attacker_loadout: Loadout,
    defender_loadout: Loadout,
    *,
    user_id: int,
    mode: BattleMode,
    battle_type: str,
    payment_method: str,
) -> int:
    equipment = loadout_equipment_for_enrichment(db, [attacker_loadout, defender_loadout])
    if not equipment:
        return 0
    equipment_ids = [int(item.id) for item in equipment]
    release_connection(db, commit=True)
    try:
        timed = await generate_equipment_enrichment(
            equipment,
            user_id=user_id,
            source="player",
            context={
                "trigger": "battle_preflight",
                "mode": mode,
                "battle_type": battle_type,
                "payment_method": payment_method,
                "equipment_ids": equipment_ids,
            },
        )
    except RuntimeError as exc:
        increment("battle.failures")
        log_exception_event(
            "battle.equipment_enrichment_failed",
            exc,
            equipment_ids=equipment_ids,
        )
        raise HTTPException(
            status_code=502,
            detail=llm_failure_public_message(exc, "装备词条补齐暂时失败，请稍后重试"),
        ) from exc
    assert isinstance(timed.data, LLMEquipmentEnrichmentResult)
    try:
        fresh_equipment = load_equipment_for_enrichment(db, object_ids=equipment_ids, only_missing=False)
        apply_equipment_enrichment_result(
            db,
            fresh_equipment,
            timed.data,
            source="battle_preflight",
            raw_response=timed.raw,
        )
    except ValueError as exc:
        increment("battle.failures")
        log_exception_event(
            "battle.equipment_enrichment_failed",
            exc,
            equipment_ids=equipment_ids,
        )
        raise HTTPException(status_code=502, detail="装备词条补齐暂时失败，请稍后重试") from exc
    return _timed_result_total_tokens(timed)


def _record_battle_result(
    db: Session,
    attacker: User,
    defender: User,
    mode: BattleMode,
    battle_type: str,
    scene: BattleScene,
    attacker_pool: str,
    attacker_snapshot: dict[str, Any],
    defender_snapshot: dict[str, Any],
    timed,
    *,
    payment_method: str = "chance",
    llm_total_tokens: int = 0,
    diamond_cost: int = 0,
    request_id: str | None = None,
) -> Battle:
    result = timed.data
    assert isinstance(result, LLMBattleResult)
    environment = result.environment
    weather = result.weather
    diamond_balance_before: int | None = None
    diamond_balance_after: int | None = None
    if payment_method == "diamonds":
        diamond_balance_before = attacker.diamonds
        attacker.diamonds -= diamond_cost
        diamond_balance_after = attacker.diamonds
    else:
        attacker.battle_chances -= 1
    winner = attacker if result.winner == "attacker" else defender if result.winner == "defender" else None
    ranked_elo_enabled = False
    attacker_elo_before = get_ranked_elo(attacker, mode, attacker_pool) if ranked_elo_enabled else None
    defender_elo_before = get_ranked_elo(defender, mode, attacker_pool) if ranked_elo_enabled else None
    attacker_elo_after = attacker_elo_before
    defender_elo_after = defender_elo_before
    if ranked_elo_enabled and attacker_elo_before is not None and defender_elo_before is not None:
        if result.winner == "draw":
            attacker_elo_after += elo_score_delta(attacker_elo_before, defender_elo_before, 0.5)
            defender_elo_after += elo_score_delta(defender_elo_before, attacker_elo_before, 0.5)
        elif winner is not None and winner.id == attacker.id:
            delta = elo_delta(attacker_elo_before, defender_elo_before)
            attacker_elo_after += delta
            defender_elo_after -= delta
        else:
            delta = elo_delta(defender_elo_before, attacker_elo_before)
            defender_elo_after += delta
            attacker_elo_after -= delta
        set_ranked_elo(attacker, mode, attacker_pool, attacker_elo_after)
        set_ranked_elo(defender, mode, attacker_pool, defender_elo_after)

    wish_points_awarded = 0
    if battle_type == "casual" and winner is not None:
        winner.wish_points = int(getattr(winner, "wish_points", 0) or 0) + 1
        wish_points_awarded = 1
    trophy_status, trophy_object = grant_battle_trophy(
        db,
        attacker,
        defender,
        battle_type,
        scene,
        winner is not None and winner.id == attacker.id,
    )
    trophy_snapshot = json.dumps(object_snapshot(trophy_object), ensure_ascii=False) if trophy_object else None
    battle = Battle(
        attacker_id=attacker.id,
        defender_id=defender.id,
        mode=mode,
        battle_type=battle_type,
        background_pool=attacker_pool,
        attacker_snapshot=json.dumps(attacker_snapshot, ensure_ascii=False),
        defender_snapshot=json.dumps(defender_snapshot, ensure_ascii=False),
        scene_id=scene.id,
        scene_snapshot_json=json.dumps(battle_scene_snapshot(scene), ensure_ascii=False),
        environment=environment,
        weather=weather,
        winner_user_id=winner.id if winner is not None else None,
        summary=result.battle_summary,
        attacker_elo_before=attacker_elo_before,
        attacker_elo_after=attacker_elo_after,
        defender_elo_before=defender_elo_before,
        defender_elo_after=defender_elo_after,
        llm_raw_response=timed.raw,
        llm_latency_ms=timed.latency_ms,
        payment_method=payment_method,
        diamond_cost=diamond_cost,
        llm_total_tokens=llm_total_tokens,
        trophy_status=trophy_status,
        trophy_object_id=trophy_object.id if trophy_object else None,
        trophy_snapshot=trophy_snapshot,
        wish_points_awarded=wish_points_awarded,
    )
    db.add(battle)
    db.flush()
    if payment_method == "diamonds":
        db.add(
            AdminAudit(
                admin_user_id=None,
                action=FRIEND_DIAMOND_CHALLENGE_BILLED_ACTION,
                target=f"battle:{battle.id}",
                detail_json=json.dumps(
                    {
                        "battle_id": battle.id,
                        "attacker_id": attacker.id,
                        "defender_id": defender.id,
                        "request_id": request_id,
                        "llm_total_tokens": llm_total_tokens,
                        "diamond_cost": diamond_cost,
                        "diamonds_before": diamond_balance_before,
                        "diamonds_after": diamond_balance_after,
                        "mode": mode,
                        "battle_type": battle_type,
                    },
                    ensure_ascii=False,
                ),
            )
        )
    if trophy_status == TROPHY_GRANTED and trophy_object is not None:
        log_event(
            logging.INFO,
            "battle.trophy_granted",
            battle_id=battle.id,
            attacker_id=attacker.id,
            defender_id=defender.id,
            object_id=trophy_object.id,
            status=trophy_status,
        )
    elif trophy_status != TROPHY_NOT_APPLICABLE:
        log_event(
            logging.INFO,
            "battle.trophy_skipped",
            battle_id=battle.id,
            attacker_id=attacker.id,
            defender_id=defender.id,
            status=trophy_status,
        )
    increment("battle.total")
    increment(f"battle.mode.{mode}")
    increment(f"battle.type.{battle_type}")
    for recipient in (attacker, defender):
        trophy_line = trophy_message_line(trophy_status, trophy_object, recipient, attacker)
        result_line = "结果：平局" if winner is None else f"胜者：{winner.nickname}"
        body = f"{attacker.nickname} 对阵 {defender.nickname}，{result_line}"
        if wish_points_awarded and winner is not None and recipient.id == winner.id:
            body = f"{body}\n获得许愿值：+{wish_points_awarded}"
        if trophy_line:
            body = f"{body}\n{trophy_line}"
        db.add(
            Message(
                user_id=recipient.id,
                kind="battle",
                title="战斗完成",
                body=body,
                related_battle_id=battle.id,
            )
        )
    log_event(
        logging.INFO,
        "battle.judgment_finished",
        attacker_id=attacker.id,
        defender_id=defender.id,
        mode=mode,
        battle_type=battle_type,
        payment_method=payment_method,
        scene_id=scene.id,
        llm_total_tokens=llm_total_tokens,
        diamond_cost=diamond_cost,
        wish_points_awarded=wish_points_awarded,
        winner_user_id=winner.id if winner is not None else None,
        winner_side=result.winner,
        latency_ms=timed.latency_ms,
    )
    return battle


async def run_battle_transaction(
    db: Session,
    attacker: User,
    mode: BattleMode,
    scene_id: str = CASUAL_SCENE_ID,
    battle_type: str = "casual",
    defender: User | None = None,
    payment_method: str = "chance",
) -> Battle:
    attacker_id = attacker.id
    fixed_defender_id = defender.id if defender is not None else None
    if battle_type == "ranked":
        raise HTTPException(status_code=400, detail="竞技模式已下线，请选择场景直接匹配")
    if payment_method not in {"chance", "diamonds"}:
        raise HTTPException(status_code=400, detail="支付方式错误")
    use_diamonds = payment_method == "diamonds"
    if use_diamonds and (battle_type != "friend" or fixed_defender_id is None):
        raise HTTPException(status_code=400, detail="钻石挑战仅支持好友切磋")
    rematch_retries = 0
    try:
        while True:
            selected_defender_id = fixed_defender_id
            if selected_defender_id is None:
                _attacker, selected_defender, _attacker_loadout, _defender_loadout, _pool, _scene = _load_battle_participants(
                    db,
                    attacker_id,
                    mode,
                    scene_id,
                    battle_type,
                    None,
                    require_battle_chance=not use_diamonds,
                )
                selected_defender_id = selected_defender.id
            release_connection(db, commit=True)

            async with _locked_battle_users([attacker_id, selected_defender_id]):
                (
                    prepared_attacker,
                    prepared_defender,
                    prepared_attacker_loadout,
                    prepared_defender_loadout,
                    prepared_pool,
                    prepared_scene,
                ) = _load_battle_participants(
                    db,
                    attacker_id,
                    mode,
                    scene_id,
                    battle_type,
                    selected_defender_id,
                    require_battle_chance=not use_diamonds,
                )
                if (
                    fixed_defender_id is None
                    and battle_type == "ranked"
                    and ranked_pair_in_cooldown(db, attacker_id, selected_defender_id, mode, prepared_pool)
                ):
                    rematch_retries += 1
                    release_connection(db, commit=True)
                    if rematch_retries >= 10:
                        raise HTTPException(status_code=404, detail=NO_RANKED_OPPONENT_DETAIL)
                    continue
                if use_diamonds and prepared_attacker.diamonds < FRIEND_DIAMOND_CHALLENGE_MIN_BALANCE:
                    raise HTTPException(status_code=400, detail="钻石不足，至少需要100钻石才能使用钻石挑战")
                fallback_llm_tokens = await _enrich_battle_equipment_preflight(
                    db,
                    prepared_attacker_loadout,
                    prepared_defender_loadout,
                    user_id=attacker_id,
                    mode=mode,
                    battle_type=battle_type,
                    payment_method=payment_method,
                )
                release_connection(db, commit=True)
                (
                    prepared_attacker,
                    prepared_defender,
                    attacker_pool,
                    battle_scene,
                    attacker_snapshot,
                    defender_snapshot,
                ) = _prepare_battle_judgment(
                    db,
                    attacker_id,
                    mode,
                    scene_id,
                    battle_type,
                    selected_defender_id,
                    require_battle_chance=not use_diamonds,
                )
                if attacker_pool != prepared_pool:
                    raise HTTPException(status_code=409, detail="阵容背景池已变化，请重试战斗")
                log_event(
                    logging.INFO,
                    "battle.judgment_started",
                    attacker_id=prepared_attacker.id,
                    defender_id=prepared_defender.id,
                    mode=mode,
                    battle_type=battle_type,
                    payment_method=payment_method,
                    background_pool=attacker_pool,
                    scene_id=battle_scene.id,
                )
                release_connection(db, commit=True)
                try:
                    timed = await judge_battle(
                        attacker_snapshot,
                        defender_snapshot,
                        user_id=attacker_id,
                        source="player",
                        context={
                            "mode": mode,
                            "battle_type": battle_type,
                            "payment_method": payment_method,
                            "background_pool": attacker_pool,
                            "scene_id": battle_scene.id,
                            "defender_id": selected_defender_id,
                        },
                    )
                except RuntimeError as exc:
                    increment("battle.failures")
                    log_exception_event(
                        "battle.judgment_failed",
                        exc,
                        attacker_id=attacker_id,
                        defender_id=selected_defender_id,
                        mode=mode,
                        battle_type=battle_type,
                        background_pool=attacker_pool,
                    )
                    raise HTTPException(
                        status_code=502,
                        detail=llm_failure_public_message(exc, "战斗判定暂时失败，请稍后重试"),
                    ) from exc

                attacker, defender, _attacker_loadout, _defender_loadout, current_pool, current_scene = _load_battle_participants(
                    db,
                    attacker_id,
                    mode,
                    scene_id,
                    battle_type,
                    selected_defender_id,
                    review_objects=False,
                    require_battle_chance=not use_diamonds,
                )
                if current_pool != attacker_pool:
                    raise HTTPException(status_code=409, detail="阵容背景池已变化，请重试战斗")
                fallback_llm_tokens += _timed_result_total_tokens(timed)
                llm_total_tokens = _battle_request_total_tokens(db, attacker_id, fallback_llm_tokens) if use_diamonds else 0
                diamond_cost = _battle_request_diamond_cost(db, attacker_id, fallback_llm_tokens) if use_diamonds else 0
                battle = _record_battle_result(
                    db,
                    attacker,
                    defender,
                    mode,
                    battle_type,
                    current_scene,
                    attacker_pool,
                    attacker_snapshot,
                    defender_snapshot,
                    timed,
                    payment_method=payment_method,
                    llm_total_tokens=llm_total_tokens,
                    diamond_cost=diamond_cost,
                    request_id=current_request_id(),
                )
                db.commit()
                db.refresh(battle)
                return battle
    except Exception:
        db.rollback()
        raise


def are_friends(db: Session, a_id: int, b_id: int) -> bool:
    from ..models import Friendship

    low, high = sorted((a_id, b_id))
    return db.scalar(select(Friendship).where(Friendship.user_a_id == low, Friendship.user_b_id == high)) is not None


def friend_count(db: Session, user_id: int) -> int:
    from ..models import Friendship

    return (
        db.scalar(
            select(func.count(Friendship.id)).where(
                or_(Friendship.user_a_id == user_id, Friendship.user_b_id == user_id)
            )
        )
        or 0
    )
