from __future__ import annotations

import asyncio
import json
import logging
import random
from contextlib import asynccontextmanager
from datetime import date
from typing import Any

from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..models import Battle, GameObject, Loadout, Message, User
from ..schemas import BattleMode
from .bitmap import bitmap_difference_ids, ensure_bitmap, has_object
from .llm import LLMBattleResult, judge_battle
from .metrics import increment
from .object_bans import ensure_object_not_banned
from .player_objects import grant_discovery
from .runtime_logging import log_event, log_exception_event

ENVIRONMENTS = ["古代竞技场", "雨后森林", "浮空遗迹", "熔岩峡谷", "海边废城", "水晶矿洞"]
WEATHERS = ["晴朗", "暴雨", "强风", "薄雾", "雷云", "干燥热浪"]
BACKGROUND_LEVELS = {"现实": 0, "历史": 1, "幻想": 2, "神话": 3}
BACKGROUND_BY_LEVEL = {level: background for background, level in BACKGROUND_LEVELS.items()}
RANKED_BACKGROUNDS = ("现实", "历史", "幻想")
TROPHY_NOT_APPLICABLE = "not_applicable"
TROPHY_GRANTED = "granted"
TROPHY_NO_CANDIDATE = "no_candidate"
ELO_FIELDS: dict[tuple[str, str], str] = {
    ("solo", "现实"): "solo_reality_elo",
    ("solo", "历史"): "solo_history_elo",
    ("solo", "幻想"): "solo_fantasy_elo",
    ("team", "现实"): "team_reality_elo",
    ("team", "历史"): "team_history_elo",
    ("team", "幻想"): "team_fantasy_elo",
}
MYTHIC_EQUIPMENT_KEYWORDS = (
    "盘古",
    "女娲",
    "哪吒",
    "孙悟空",
    "定海神针",
    "金箍棒",
    "风火轮",
    "神器",
    "神兵",
    "神针",
    "神斧",
    "神轮",
    "龙宫",
    "天庭",
    "开天辟地",
    "镇海",
    "龙王",
)
FANTASY_EQUIPMENT_KEYWORDS = (
    "魔法",
    "法杖",
    "灵镜",
    "鬼魂",
    "灵体",
    "幻境",
    "咒",
    "符",
    "妖",
    "魔",
    "亡灵",
    "灵",
    "圣",
)
HISTORICAL_EQUIPMENT_KEYWORDS = (
    "古代",
    "青铜",
    "汉代",
    "唐代",
    "宋代",
    "明代",
    "清代",
    "维京",
    "罗马",
    "武士",
    "骑士",
    "文物",
    "出土",
)
LARGE_SYSTEM_EQUIPMENT_KEYWORDS = (
    "航空母舰",
    "航母",
    "战列舰",
    "潜艇",
    "空间站",
    "电站",
    "核电站",
    "发电站",
)
EQUIPMENT_PREREQUISITE_KEYWORDS = (
    "多人",
    "舰员",
    "船员",
    "机组",
    "操作员",
    "驾驶员",
    "燃料",
    "弹药",
    "后勤",
    "基础设施",
    "权限",
    "启动码",
    "认证",
    "补给",
    "供电",
    "维护",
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


def loadout_to_snapshot(db: Session, loadout: Loadout, battle_pool: str | None = None) -> dict[str, Any]:
    data = json.loads(loadout.data_json)
    if battle_pool is None:
        battle_pool = loadout_background_pool(db, loadout)
    members = []
    for member in data["members"]:
        character = db.get(GameObject, member["character_id"])
        if character is None:
            raise HTTPException(status_code=400, detail="阵容成员不存在，请重新保存阵容")
        ensure_object_not_banned(character, "出战")
        equipment = [db.get(GameObject, item_id) for item_id in member.get("equipment_ids", [])]
        for item in equipment:
            if item is not None:
                ensure_object_not_banned(item, "出战")
        members.append(
            {
                "character": object_snapshot(character),
                "equipment": [equipment_snapshot(item, character, battle_pool) for item in equipment if item],
            }
        )
    return {"mode": loadout.mode, "battle_pool": battle_pool, "members": members}


def infer_equipment_background(equipment: GameObject) -> str:
    if equipment.background in BACKGROUND_LEVELS:
        return equipment.background
    text = f"{equipment.name} {equipment.description or ''}"
    if any(keyword in text for keyword in MYTHIC_EQUIPMENT_KEYWORDS):
        return "神话"
    if any(keyword in text for keyword in FANTASY_EQUIPMENT_KEYWORDS):
        return "幻想"
    if any(keyword in text for keyword in HISTORICAL_EQUIPMENT_KEYWORDS):
        return "历史"
    return "现实"


def equipment_effect_context(equipment: GameObject, character: GameObject | None, battle_pool: str) -> dict[str, Any]:
    inferred_background = infer_equipment_background(equipment)
    character_background = character.background if character and character.background in BACKGROUND_LEVELS else battle_pool
    character_level = BACKGROUND_LEVELS.get(character_background, BACKGROUND_LEVELS.get(battle_pool, 0))
    equipment_level = BACKGROUND_LEVELS.get(inferred_background, 0)
    limited_by_background = equipment_level - character_level >= 2
    equipment_name = equipment.name
    character_name = character.name if character else "未知生物"
    if limited_by_background:
        effect_note = (
            f"{equipment_name}被判定为{inferred_background}装备，明显高于{character_name}的{character_background}背景；"
            "只有这种画风差距明显的情况才需要提示效果折损。"
        )
    else:
        effect_note = f"{equipment_name}与{character_name}未发现明显画风断层，默认按可发挥合理效用处理。"
    text = f"{equipment.name} {equipment.description or ''}"
    description_text = equipment.description or ""
    complex_equipment = any(keyword in text for keyword in LARGE_SYSTEM_EQUIPMENT_KEYWORDS) or any(
        keyword in description_text for keyword in EQUIPMENT_PREREQUISITE_KEYWORDS
    )
    if limited_by_background:
        usability_note = (
            f"{character_name}使用{equipment_name}存在明显画风不匹配；"
            "仅在这种差距清楚可见时提示效果折损。"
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


def grant_ranked_trophy(
    db: Session,
    attacker: User,
    defender: User,
    battle_type: str,
    attacker_won: bool,
) -> tuple[str, GameObject | None]:
    if battle_type != "ranked" or not attacker_won:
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


def find_match(db: Session, user: User, mode: BattleMode, attacker_loadout: Loadout) -> tuple[User, Loadout]:
    own_pool = loadout_background_pool(db, attacker_loadout)
    own_elo = get_ranked_elo(user, mode, own_pool)
    all_candidates = db.execute(
        select(User, Loadout)
        .join(Loadout, Loadout.user_id == User.id)
        .where(User.id != user.id, Loadout.mode == mode)
    ).all()
    same_pool_candidates = [
        (candidate, loadout)
        for candidate, loadout in all_candidates
        if _candidate_loadout_pool(db, loadout) == own_pool
    ]
    if not same_pool_candidates:
        raise HTTPException(status_code=404, detail=f"暂时没有{own_pool}池的防守阵容")
    if own_elo is None:
        return random.choice(same_pool_candidates)
    candidates = []
    tolerance = 100
    while tolerance <= 1000 and not candidates:
        for candidate, loadout in same_pool_candidates:
            candidate_elo = get_ranked_elo(candidate, mode, own_pool)
            if candidate_elo is None:
                continue
            if abs(candidate_elo - own_elo) <= tolerance:
                candidates.append((candidate, loadout))
        tolerance += 100
    return min(
        candidates or same_pool_candidates,
        key=lambda row: abs((get_ranked_elo(row[0], mode, own_pool) or 1000) - own_elo),
    )


async def run_battle(
    db: Session,
    attacker: User,
    mode: BattleMode,
    battle_type: str,
    defender: User | None = None,
) -> Battle:
    reset_daily_counters(attacker)
    if attacker.battle_chances <= 0:
        raise HTTPException(status_code=400, detail="今日对战次数已用完")
    attacker_loadout = db.scalar(select(Loadout).where(Loadout.user_id == attacker.id, Loadout.mode == mode))
    if not attacker_loadout:
        raise HTTPException(status_code=400, detail="请先设置出战阵容")
    attacker_pool = loadout_background_pool(db, attacker_loadout)
    if defender is None:
        defender, defender_loadout = find_match(db, attacker, mode, attacker_loadout)
    else:
        defender_loadout = db.scalar(select(Loadout).where(Loadout.user_id == defender.id, Loadout.mode == mode))
        if not defender_loadout:
            detail = "好友尚未设置该模式阵容" if battle_type == "friend" else "对手尚未设置该模式阵容"
            raise HTTPException(status_code=400, detail=detail)
        defender_pool = loadout_background_pool(db, defender_loadout)
        if defender_pool != attacker_pool:
            detail = f"双方阵容背景池不一致：{attacker_pool} vs {defender_pool}"
            raise HTTPException(status_code=400, detail=detail)

    attacker.battle_chances -= 1
    attacker_snapshot = loadout_to_snapshot(db, attacker_loadout, attacker_pool)
    defender_snapshot = loadout_to_snapshot(db, defender_loadout, attacker_pool)
    environment = random.choice(ENVIRONMENTS)
    weather = random.choice(WEATHERS)
    log_event(
        logging.INFO,
        "battle.judgment_started",
        attacker_id=attacker.id,
        defender_id=defender.id,
        mode=mode,
        battle_type=battle_type,
        environment=environment,
        weather=weather,
    )
    try:
        timed = await judge_battle(attacker_snapshot, defender_snapshot, environment, weather)
    except RuntimeError as exc:
        increment("battle.failures")
        log_exception_event(
            "battle.judgment_failed",
            exc,
            attacker_id=attacker.id,
            defender_id=defender.id,
            mode=mode,
            battle_type=battle_type,
            environment=environment,
            weather=weather,
        )
        raise HTTPException(status_code=502, detail="战斗判定暂时失败，请稍后重试") from exc
    result = timed.data
    assert isinstance(result, LLMBattleResult)
    winner = attacker if result.winner == "attacker" else defender
    log_event(
        logging.INFO,
        "battle.judgment_finished",
        attacker_id=attacker.id,
        defender_id=defender.id,
        mode=mode,
        battle_type=battle_type,
        winner_user_id=winner.id,
        winner_side=result.winner,
        latency_ms=timed.latency_ms,
    )

    ranked_elo_enabled = battle_type == "ranked" and get_ranked_elo(attacker, mode, attacker_pool) is not None
    attacker_elo_before = get_ranked_elo(attacker, mode, attacker_pool) if ranked_elo_enabled else None
    defender_elo_before = get_ranked_elo(defender, mode, attacker_pool) if ranked_elo_enabled else None
    attacker_elo_after = attacker_elo_before
    defender_elo_after = defender_elo_before
    if ranked_elo_enabled and attacker_elo_before is not None and defender_elo_before is not None:
        if winner.id == attacker.id:
            delta = elo_delta(attacker_elo_before, defender_elo_before)
            attacker_elo_after += delta
            defender_elo_after -= delta
        else:
            delta = elo_delta(defender_elo_before, attacker_elo_before)
            defender_elo_after += delta
            attacker_elo_after -= delta
        set_ranked_elo(attacker, mode, attacker_pool, attacker_elo_after)
        set_ranked_elo(defender, mode, attacker_pool, defender_elo_after)

    trophy_status, trophy_object = grant_ranked_trophy(db, attacker, defender, battle_type, winner.id == attacker.id)
    trophy_snapshot = json.dumps(object_snapshot(trophy_object), ensure_ascii=False) if trophy_object else None

    battle = Battle(
        attacker_id=attacker.id,
        defender_id=defender.id,
        mode=mode,
        battle_type=battle_type,
        background_pool=attacker_pool,
        attacker_snapshot=json.dumps(attacker_snapshot, ensure_ascii=False),
        defender_snapshot=json.dumps(defender_snapshot, ensure_ascii=False),
        environment=environment,
        weather=weather,
        winner_user_id=winner.id,
        summary=result.battle_summary,
        attacker_elo_before=attacker_elo_before,
        attacker_elo_after=attacker_elo_after,
        defender_elo_before=defender_elo_before,
        defender_elo_after=defender_elo_after,
        llm_raw_response=timed.raw,
        llm_latency_ms=timed.latency_ms,
        trophy_status=trophy_status,
        trophy_object_id=trophy_object.id if trophy_object else None,
        trophy_snapshot=trophy_snapshot,
    )
    db.add(battle)
    db.flush()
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
        body = f"{attacker.nickname} 对阵 {defender.nickname}，胜者：{winner.nickname}"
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
    return battle


async def run_battle_transaction(
    db: Session,
    attacker: User,
    mode: BattleMode,
    battle_type: str,
    defender: User | None = None,
) -> Battle:
    try:
        reset_daily_counters(attacker)
        if attacker.battle_chances <= 0:
            raise HTTPException(status_code=400, detail="今日对战次数已用完")
        attacker_loadout = db.scalar(select(Loadout).where(Loadout.user_id == attacker.id, Loadout.mode == mode))
        if not attacker_loadout:
            raise HTTPException(status_code=400, detail="请先设置出战阵容")
        selected_defender = defender
        if selected_defender is None:
            selected_defender, _ = find_match(db, attacker, mode, attacker_loadout)

        async with _locked_battle_users([attacker.id, selected_defender.id]):
            db.refresh(attacker)
            db.refresh(selected_defender)
            battle = await run_battle(db, attacker, mode, battle_type, defender=selected_defender)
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
