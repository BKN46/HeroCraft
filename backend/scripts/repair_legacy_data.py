from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from backend.app.config import settings  # noqa: E402
from backend.app.db import SessionLocal  # noqa: E402
from backend.app.models import (  # noqa: E402
    Battle,
    GameObject,
    LeaderboardCache,
    Loadout,
    Message,
    PlayerBitmap,
    PlayerDiscovery,
    Recipe,
    User,
)
from backend.app.services.battle import BACKGROUND_LEVELS, elo_delta, elo_score_delta, get_ranked_elo, reset_user_elo, set_ranked_elo  # noqa: E402
from backend.app.services.bitmap import set_object  # noqa: E402
from backend.app.services.craft import load_recipe_cache  # noqa: E402
from backend.app.services.llm_usage import parse_llm_usage, record_llm_usage  # noqa: E402
from backend.app.services.llm_providers import initialize_llm_provider, provider_config  # noqa: E402


VALID_TYPES = {"element", "item", "equipment", "creature", "concept"}
VALID_BACKGROUNDS = {"现实", "历史", "幻想", "神话"}
FANTASY_NAMES = {"鬼", "幽灵", "亡灵", "吸血鬼", "僵尸", "狼人", "精灵", "怪物", "史莱姆"}
MYTH_NAMES = {
    "龙",
    "凤凰",
    "始龙",
    "祖龙",
    "盘古",
    "女娲",
    "玄武",
    "玄冥",
    "波塞冬",
    "龙王",
    "雷神",
    "瘟神",
    "混沌",
    "罗睺",
    "雨师",
    "土地公",
    "烛龙",
    "元凤",
    "神仙",
}
HISTORY_NAMES = {"陶工", "林则徐", "黑旋风", "维京人"}
REAL_CREATURE_HINTS = ("动物", "鱼", "鸟", "两栖", "甲壳", "微生物", "现实", "生活在", "栖息")
CONCEPT_NAMES = {
    "生命",
    "地热能",
    "地热发电",
    "蒸汽动力",
    "降水",
    "爆炸",
    "二次爆炸",
    "连锁爆炸",
    "粉尘爆炸",
    "能量",
    "动力",
    "瘴气",
    "尘劫",
}
FANTASY_CHAIN_RE = re.compile(r"(融合|诞生|由.+与.+|之力|掌控|司掌|神力|魔|精灵|巨神|祖龙|龙王|瘟神|神龙)")
ASCII_RE = re.compile(r"[A-Za-z]")
CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")


@dataclass
class RepairDecision:
    object_id: int
    name: str
    action: str
    reason: str
    updates: dict[str, Any] = field(default_factory=dict)


def sqlite_path_from_url(url: str) -> Path:
    if not url.startswith("sqlite:///"):
        raise ValueError("repair script currently supports sqlite:/// URLs only")
    return Path(url.replace("sqlite:///", "", 1)).resolve()


def _is_plain_english_name(name: str) -> bool:
    stripped = name.strip()
    if not ASCII_RE.search(stripped):
        return False
    compact = stripped.replace(" ", "")
    if compact.isupper() and 2 <= len(compact) <= 12:
        return False
    return True


def _chinese_or_acronym(name: str) -> bool:
    stripped = name.strip()
    compact = stripped.replace(" ", "")
    return bool(CJK_RE.search(stripped)) or bool(compact.isupper() and 2 <= len(compact) <= 12)


def _deterministic_decision(obj: GameObject) -> RepairDecision:
    updates: dict[str, Any] = {}
    if obj.type == "character":
        updates["type"] = "creature"
    elif obj.type not in VALID_TYPES:
        return RepairDecision(obj.id, obj.name, "delete", f"未知对象类型：{obj.type}")

    if _is_plain_english_name(obj.name):
        return RepairDecision(obj.id, obj.name, "delete", "普通英文对象名不符合新标准", updates)
    if not _chinese_or_acronym(obj.name):
        return RepairDecision(obj.id, obj.name, "delete", "对象名既不是中文也不是允许的缩写", updates)

    text = " ".join(part for part in [obj.name, obj.description or "", obj.character_summary or ""] if part)
    if obj.name in CONCEPT_NAMES:
        updates["type"] = "concept"
        for key in ("character_summary", "background", "specialty", "weakness"):
            updates[key] = None

    result_type = updates.get("type", obj.type)
    if result_type == "creature":
        if obj.name in FANTASY_NAMES or "稳定幻想母题" in text or "怪谈" in text:
            updates["background"] = "幻想"
        elif obj.name in MYTH_NAMES or "神话" in text or "山海经" in text or "龙生九子" in text or "创世" in text or "原初" in text:
            updates["background"] = "神话"
        elif obj.name in HISTORY_NAMES or "历史" in text or "清朝" in text or "水浒传" in text or "化石" in text or "白垩纪" in text:
            updates["background"] = "历史"
        elif any(hint in text for hint in REAL_CREATURE_HINTS):
            updates["background"] = "现实"
        elif obj.background not in VALID_BACKGROUNDS:
            updates["background"] = "幻想"

        background = updates.get("background", obj.background)
        if background == "幻想" and FANTASY_CHAIN_RE.search(text) and obj.name not in MYTH_NAMES:
            return RepairDecision(obj.id, obj.name, "delete", "无明确作品或神话来源的幻想链生物", updates)
        if not obj.description:
            updates["description"] = f"{obj.name}。"
        if not obj.character_summary:
            updates["character_summary"] = f"{obj.name}。"
        if not obj.specialty:
            updates["specialty"] = "依据其来源发挥能力"
        if not obj.weakness:
            updates["weakness"] = "受其来源设定限制"
    else:
        for key in ("character_summary", "background", "specialty", "weakness"):
            if getattr(obj, key):
                updates[key] = None

    if obj.description and ASCII_RE.search(obj.description):
        updates["description"] = f"{obj.name}。"

    return RepairDecision(
        obj.id,
        obj.name,
        "update" if updates else "keep",
        "确定性规则修复" if updates else "符合确定性规则",
        updates,
    )


async def _llm_review(objects: list[GameObject], decisions: dict[int, RepairDecision]) -> dict[int, RepairDecision]:
    provider = provider_config(config=settings)
    if not provider.configured or settings.llm_mock:
        return decisions
    candidates = [
        obj
        for obj in objects
        if decisions[obj.id].action != "delete" and (obj.type in {"creature", "character"} or ASCII_RE.search(obj.description or ""))
    ]
    if not candidates:
        return decisions
    for start in range(0, len(candidates), 40):
        batch = candidates[start : start + 40]
        prompt = {
            "task": "HeroCraft 旧对象数据审计",
            "requirements": [
                "只返回严格 JSON。",
                "对每个对象判断 keep、update 或 delete。",
                "删除没有现实、历史、明确幻想作品、稳定幻想母题或神话依据的对象。",
                "对 creature 的 background 按以下定义分类：现实=现实逻辑核心，历史=历史记载可带浪漫主义要素，幻想=幻想作品或稳定幻想母题且战斗力相对可控，神话=神话/宗教或幻想作品中的超级存在。",
                "边界示例：鬼/幽灵通常应为 幻想；始龙/祖龙或创世/始祖龙通常应为 神话。",
                "抽象且非实体的想法使用 concept。",
                "如果保留对象，请把英文描述改写为简洁中文。",
                "除 JSON 字段名、枚举值和必要缩写外，所有自然语言必须使用简体中文。",
            ],
            "objects": [
                {
                    "id": obj.id,
                    "name": obj.name,
                    "type": obj.type,
                    "background": obj.background,
                    "description": obj.description,
                    "character_summary": obj.character_summary,
                }
                for obj in batch
            ],
            "schema": {
                "items": [
                    {
                        "id": "数字",
                        "action": "keep|update|delete",
                        "reason": "中文原因",
                        "type": "可选，填写 element|item|equipment|creature|concept 之一",
                        "background": "可选，填写 现实|历史|幻想|神话 之一",
                        "description": "可选中文描述",
                    }
                ]
            },
        }
        try:
            started = time.perf_counter()
            usage = None
            async with httpx.AsyncClient(timeout=60) as client:
                response = await client.post(
                    provider.chat_completions_url,
                    headers=provider.headers(),
                    json={
                        "model": provider.model,
                        "messages": [
                            {"role": "system", "content": "你是严格的 JSON 数据审计员。只返回严格 JSON；除字段名和枚举值外，所有自然语言必须使用简体中文。"},
                            {"role": "user", "content": json.dumps(prompt, ensure_ascii=False)},
                        ],
                        "response_format": {"type": "json_object"},
                        **provider.extra_body,
                    },
                )
                response.raise_for_status()
            response_payload = response.json()
            usage = parse_llm_usage(response_payload)
            content = response_payload["choices"][0]["message"]["content"]
            record_llm_usage(
                feature="legacy_repair",
                provider=provider.name,
                model=provider.model,
                status="success",
                source="script",
                attempt=1,
                usage=usage,
                latency_ms=int((time.perf_counter() - started) * 1000),
                context={"object_ids": [int(obj.id) for obj in batch], "batch_size": len(batch)},
            )
            payload = json.loads(content)
        except Exception as exc:
            record_llm_usage(
                feature="legacy_repair",
                provider=provider.name,
                model=provider.model,
                status="validation_error" if isinstance(exc, (KeyError, json.JSONDecodeError, ValueError)) else "error",
                source="script",
                attempt=1,
                usage=usage,
                latency_ms=int((time.perf_counter() - started) * 1000),
                error_type=type(exc).__name__,
                error_message=str(exc),
                context={"object_ids": [int(obj.id) for obj in batch], "batch_size": len(batch)},
            )
            continue
        if isinstance(payload, list):
            items = payload
        elif isinstance(payload, dict):
            items = payload.get("items", [])
        else:
            items = []
        for item in items:
            if not isinstance(item, dict):
                continue
            obj_id = int(item.get("id", 0) or 0)
            if obj_id not in decisions:
                continue
            action = item.get("action")
            if action == "delete":
                decisions[obj_id] = RepairDecision(obj_id, decisions[obj_id].name, "delete", item.get("reason") or "LLM 自评删除")
                continue
            if action == "update":
                updates = dict(decisions[obj_id].updates)
                if item.get("type") in VALID_TYPES:
                    updates["type"] = item["type"]
                if item.get("background") in VALID_BACKGROUNDS:
                    updates["background"] = item["background"]
                if item.get("description"):
                    updates["description"] = item["description"]
                decisions[obj_id] = RepairDecision(
                    obj_id,
                    decisions[obj_id].name,
                    "update",
                    item.get("reason") or "LLM 自评修复",
                    updates,
                )
    return decisions


def _object_ids_in_snapshot(raw: str) -> set[int]:
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return set()
    ids: set[int] = set()
    for member in payload.get("members", []):
        character = member.get("character") or {}
        if isinstance(character.get("id"), int):
            ids.add(character["id"])
        for equipment in member.get("equipment", []):
            if isinstance(equipment.get("id"), int):
                ids.add(equipment["id"])
    return ids


def _rebuild_bitmaps(db: Session) -> None:
    db.execute(delete(PlayerBitmap))
    db.flush()
    rows = db.execute(select(PlayerDiscovery.user_id, PlayerDiscovery.object_id).order_by(PlayerDiscovery.user_id)).all()
    for user_id, object_id in rows:
        set_object(db, int(user_id), int(object_id))


def _recalculate_elo(db: Session) -> None:
    for user in db.scalars(select(User)).all():
        reset_user_elo(user)
    db.flush()
    battles = db.scalars(select(Battle).where(Battle.battle_type == "ranked").order_by(Battle.created_at.asc(), Battle.id.asc())).all()
    for battle in battles:
        background_pool = battle.background_pool
        attacker = db.get(User, battle.attacker_id)
        defender = db.get(User, battle.defender_id)
        if not attacker or not defender:
            continue
        attacker_elo = get_ranked_elo(attacker, battle.mode, background_pool)
        defender_elo = get_ranked_elo(defender, battle.mode, background_pool)
        if attacker_elo is None or defender_elo is None:
            battle.attacker_elo_before = None
            battle.attacker_elo_after = None
            battle.defender_elo_before = None
            battle.defender_elo_after = None
            continue
        battle.attacker_elo_before = attacker_elo
        battle.defender_elo_before = defender_elo
        if battle.winner_user_id is None:
            attacker_elo += elo_score_delta(battle.attacker_elo_before, battle.defender_elo_before, 0.5)
            defender_elo += elo_score_delta(battle.defender_elo_before, battle.attacker_elo_before, 0.5)
        elif battle.winner_user_id == attacker.id:
            delta = elo_delta(attacker_elo, defender_elo)
            attacker_elo += delta
            defender_elo -= delta
        else:
            delta = elo_delta(defender_elo, attacker_elo)
            defender_elo += delta
            attacker_elo -= delta
        set_ranked_elo(attacker, battle.mode, background_pool, attacker_elo)
        set_ranked_elo(defender, battle.mode, background_pool, defender_elo)
        battle.attacker_elo_after = attacker_elo
        battle.defender_elo_after = defender_elo


def _apply_decisions(db: Session, decisions: dict[int, RepairDecision]) -> dict[str, int]:
    stats = {
        "updated_objects": 0,
        "deleted_objects": 0,
        "deleted_recipes": 0,
        "failed_recipes": 0,
        "deleted_loadouts": 0,
        "deleted_battles": 0,
        "deleted_orphan_discoveries": 0,
        "cleaned_orphan_recipes": 0,
    }
    delete_ids = {decision.object_id for decision in decisions.values() if decision.action == "delete"}

    for decision in decisions.values():
        if decision.action != "update" or decision.object_id in delete_ids:
            continue
        obj = db.get(GameObject, decision.object_id)
        if not obj:
            continue
        for key, value in decision.updates.items():
            setattr(obj, key, value)
        stats["updated_objects"] += 1
    db.flush()

    existing_ids = set(db.scalars(select(GameObject.id)).all())
    for discovery in db.scalars(select(PlayerDiscovery)).all():
        if discovery.object_id not in existing_ids or discovery.object_id in delete_ids:
            db.delete(discovery)
            stats["deleted_orphan_discoveries"] += 1
    db.flush()

    recipes = db.scalars(select(Recipe)).all()
    for recipe in recipes:
        missing_ingredient = (
            recipe.ingredient_a_id in delete_ids
            or recipe.ingredient_b_id in delete_ids
            or recipe.ingredient_a_id not in existing_ids
            or recipe.ingredient_b_id not in existing_ids
        )
        missing_result = recipe.result_object_id is not None and (
            recipe.result_object_id in delete_ids or recipe.result_object_id not in existing_ids
        )
        if missing_ingredient:
            db.delete(recipe)
            stats["deleted_recipes"] += 1
            stats["cleaned_orphan_recipes"] += 1
        elif missing_result:
            recipe.failed = True
            recipe.result_object_id = None
            recipe.failure_reason = "旧数据清理：产物不符合新标准"
            stats["failed_recipes"] += 1
            stats["cleaned_orphan_recipes"] += 1
    db.flush()

    for obj in db.scalars(select(GameObject)).all():
        if obj.type != "creature":
            obj.background = None
            obj.character_summary = None
            obj.specialty = None
            obj.weakness = None
        if obj.description and ASCII_RE.search(obj.description):
            obj.description = f"{obj.name}。"
    db.flush()

    for loadout in db.scalars(select(Loadout)).all():
        try:
            data = json.loads(loadout.data_json)
        except json.JSONDecodeError:
            db.delete(loadout)
            stats["deleted_loadouts"] += 1
            continue
        delete_loadout = False
        for member in data.get("members", []):
            if int(member.get("character_id") or 0) in delete_ids:
                delete_loadout = True
                break
            member["equipment_ids"] = [item_id for item_id in member.get("equipment_ids", []) if int(item_id) not in delete_ids]
        if delete_loadout:
            db.delete(loadout)
            stats["deleted_loadouts"] += 1
        else:
            loadout.data_json = json.dumps(data, ensure_ascii=False)
    db.flush()

    for battle in db.scalars(select(Battle)).all():
        snapshot_ids = _object_ids_in_snapshot(battle.attacker_snapshot) | _object_ids_in_snapshot(battle.defender_snapshot)
        if snapshot_ids & delete_ids:
            db.execute(delete(Message).where(Message.related_battle_id == battle.id))
            db.delete(battle)
            stats["deleted_battles"] += 1
    db.flush()

    db.execute(delete(PlayerDiscovery).where(PlayerDiscovery.object_id.in_(delete_ids)))
    for obj_id in sorted(delete_ids):
        obj = db.get(GameObject, obj_id)
        if obj:
            db.delete(obj)
            stats["deleted_objects"] += 1
    db.flush()

    db.execute(delete(LeaderboardCache))
    _rebuild_bitmaps(db)
    _recalculate_elo(db)
    load_recipe_cache(db)
    return stats


async def build_decisions(db: Session) -> dict[int, RepairDecision]:
    initialize_llm_provider(db)
    objects = db.scalars(select(GameObject).order_by(GameObject.id.asc())).all()
    decisions = {obj.id: _deterministic_decision(obj) for obj in objects}
    return await _llm_review(objects, decisions)


def _write_report(path: Path, decisions: dict[int, RepairDecision], applied: bool, stats: dict[str, int] | None) -> None:
    items = [
        {
            "object_id": decision.object_id,
            "name": decision.name,
            "action": decision.action,
            "reason": decision.reason,
            "updates": decision.updates,
        }
        for decision in decisions.values()
        if decision.action != "keep"
    ]
    summary: dict[str, Any] = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "applied": applied,
        "database_url": settings.database_url,
        "llm_review": bool(provider_config(config=settings).configured and not settings.llm_mock),
        "counts": {
            "keep": sum(1 for decision in decisions.values() if decision.action == "keep"),
            "update": sum(1 for decision in decisions.values() if decision.action == "update"),
            "delete": sum(1 for decision in decisions.values() if decision.action == "delete"),
        },
        "apply_stats": stats or {},
        "items": items,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")


async def async_main() -> int:
    parser = argparse.ArgumentParser(description="Repair HeroCraft legacy generated data under the stricter standards.")
    parser.add_argument("--apply", action="store_true", help="Apply repairs. Without this flag only a JSON report is written.")
    parser.add_argument("--report", type=Path, default=ROOT / "backend" / "data" / "legacy-repair-report.json")
    args = parser.parse_args()

    backup_path: Path | None = None
    if args.apply:
        source = sqlite_path_from_url(settings.database_url)
        backup_dir = source.parent / "backups"
        backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        backup_path = backup_dir / f"{source.stem}-repair-{stamp}.db"
        shutil.copy2(source, backup_path)

    with SessionLocal() as db:
        decisions = await build_decisions(db)
        stats = None
        if args.apply:
            stats = _apply_decisions(db, decisions)
            db.commit()
        _write_report(args.report, decisions, args.apply, stats)

    print(json.dumps({"report": str(args.report), "applied": args.apply, "backup": str(backup_path) if backup_path else None}, ensure_ascii=False))
    return 0


def main() -> int:
    import asyncio

    return asyncio.run(async_main())


if __name__ == "__main__":
    raise SystemExit(main())
