from __future__ import annotations

import base64
import hashlib
import hmac
import json
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import GameObject, SpeedrunChallengeSetting, SpeedrunRecord, User, utcnow
from ..schemas import CraftOperation
from .bitmap import has_object
from .bootstrap import INITIAL_OBJECTS
from .craft import craft_objects
from .object_bans import ensure_object_not_banned

SPEEDRUN_MAX_STEPS = 200
SPEEDRUN_MAIN_CHALLENGE_KEY = "main"
DEFAULT_MAIN_CHALLENGE_OBJECT_ID = 96449
SPEEDRUN_TOKEN_VERSION = 1


def _json_dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def _b64encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64decode(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode((value + padding).encode("ascii"))


def _signature(payload_bytes: bytes) -> str:
    return _b64encode(hmac.new(settings.secret_key.encode("utf-8"), payload_bytes, hashlib.sha256).digest())


def _token_digest(token: str | None) -> str | None:
    if not token:
        return None
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def encode_speedrun_token(payload: dict[str, Any]) -> str:
    payload_bytes = _json_dumps(payload).encode("utf-8")
    return f"{_b64encode(payload_bytes)}.{_signature(payload_bytes)}"


def decode_speedrun_token(token: str) -> dict[str, Any]:
    try:
        payload_b64, signature = token.split(".", 1)
        payload_bytes = _b64decode(payload_b64)
        if not hmac.compare_digest(_signature(payload_bytes), signature):
            raise ValueError("bad signature")
        payload = json.loads(payload_bytes)
    except Exception as exc:
        raise HTTPException(status_code=400, detail="竞速步骤凭证无效，请重置后再试") from exc
    if not isinstance(payload, dict) or payload.get("v") != SPEEDRUN_TOKEN_VERSION:
        raise HTTPException(status_code=400, detail="竞速步骤凭证版本无效，请重置后再试")
    return payload


def _unique_ids(values: list[int]) -> list[int]:
    result: list[int] = []
    seen: set[int] = set()
    for value in values:
        item = int(value)
        if item <= 0 or item in seen:
            continue
        seen.add(item)
        result.append(item)
    return result


def inventory_hash(object_ids: list[int]) -> str:
    normalized = ",".join(str(item) for item in sorted(_unique_ids(object_ids)))
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def initial_speedrun_objects(db: Session, user: User) -> list[GameObject]:
    names = [item["name"] for item in INITIAL_OBJECTS]
    objects = db.scalars(
        select(GameObject).where(GameObject.type == "element", GameObject.name.in_(names))
    ).all()
    by_name = {item.name: item for item in objects}
    ordered = [by_name[name] for name in names if name in by_name]
    if len(ordered) != len(names):
        raise HTTPException(status_code=500, detail="基础元素未初始化")
    missing = [item.name for item in ordered if not has_object(db, user.id, item.id)]
    if missing:
        raise HTTPException(status_code=400, detail=f"缺少竞速基础元素：{', '.join(missing)}")
    return ordered


def initial_speedrun_object_ids(db: Session, user: User) -> list[int]:
    return [int(item.id) for item in initial_speedrun_objects(db, user)]


def speedrun_object_snapshot(obj: GameObject) -> dict[str, Any]:
    return {
        "id": int(obj.id),
        "name": obj.name,
        "emoji": obj.emoji,
        "type": obj.type,
        "description": obj.description,
        "character_summary": obj.character_summary,
        "background": obj.background,
        "specialty": obj.specialty,
        "weakness": obj.weakness,
        "is_banned": bool(obj.is_banned),
    }


def main_challenge_object_id(db: Session) -> int | None:
    setting = db.get(SpeedrunChallengeSetting, SPEEDRUN_MAIN_CHALLENGE_KEY)
    if setting is None or setting.object_id is None:
        return DEFAULT_MAIN_CHALLENGE_OBJECT_ID
    return int(setting.object_id)


def main_challenge_object(db: Session) -> tuple[int | None, GameObject | None, str | None]:
    object_id = main_challenge_object_id(db)
    if object_id is None:
        return None, None, "尚未设置主挑战对象"
    obj = db.get(GameObject, object_id)
    if obj is None:
        return object_id, None, f"主挑战对象 #{object_id} 不存在，请在后台重新设置"
    if obj.is_banned:
        return object_id, None, f"主挑战对象 #{object_id} 已封禁，请在后台重新设置"
    return object_id, obj, None


def set_main_challenge_object(db: Session, admin: User, object_id: int) -> tuple[int, GameObject]:
    obj = db.get(GameObject, object_id)
    if obj is None:
        raise HTTPException(status_code=404, detail="主挑战对象不存在")
    ensure_object_not_banned(obj, "作为竞速主挑战")
    setting = db.get(SpeedrunChallengeSetting, SPEEDRUN_MAIN_CHALLENGE_KEY)
    if setting is None:
        setting = SpeedrunChallengeSetting(key=SPEEDRUN_MAIN_CHALLENGE_KEY)
        db.add(setting)
    setting.object_id = int(object_id)
    setting.updated_by_user_id = int(admin.id)
    setting.updated_at = utcnow()
    db.flush()
    return int(object_id), obj


def _validate_speedrun_start(
    db: Session,
    user: User,
    step_index: int,
    inventory_object_ids: list[int],
    previous_step_token: str | None,
) -> tuple[list[int], str, dict[str, Any] | None]:
    if step_index > SPEEDRUN_MAX_STEPS:
        raise HTTPException(status_code=400, detail="竞速最多 200 步，请提交或重置")
    inventory_ids = _unique_ids(inventory_object_ids)
    if len(inventory_ids) != len(inventory_object_ids):
        raise HTTPException(status_code=400, detail="竞速对象清单不能包含重复或无效对象")
    current_hash = inventory_hash(inventory_ids)
    if previous_step_token is None:
        if step_index != 1:
            raise HTTPException(status_code=400, detail="竞速步数不连续，请重置后再试")
        initial_ids = initial_speedrun_object_ids(db, user)
        if set(inventory_ids) != set(initial_ids):
            raise HTTPException(status_code=400, detail="竞速必须从水、火、土、风开始")
        return inventory_ids, current_hash, None

    previous = decode_speedrun_token(previous_step_token)
    if int(previous.get("user_id") or 0) != int(user.id):
        raise HTTPException(status_code=400, detail="竞速步骤凭证不属于当前玩家")
    if int(previous.get("step_index") or 0) != step_index - 1:
        raise HTTPException(status_code=400, detail="竞速步数不连续，请重置后再试")
    if previous.get("inventory_after_hash") != current_hash:
        raise HTTPException(status_code=400, detail="竞速对象清单与上一步不一致，请重置后再试")
    return inventory_ids, current_hash, previous


async def craft_speedrun_step(
    db: Session,
    user: User,
    *,
    step_index: int,
    inventory_object_ids: list[int],
    previous_step_token: str | None,
    ingredient_ids: list[int],
    operation: CraftOperation,
) -> dict[str, Any]:
    inventory_ids, before_hash, _previous = _validate_speedrun_start(
        db,
        user,
        step_index,
        inventory_object_ids,
        previous_step_token,
    )
    if len(ingredient_ids) != 2:
        raise HTTPException(status_code=422, detail="竞速合成需要两个材料")
    if any(int(item) not in set(inventory_ids) for item in ingredient_ids):
        raise HTTPException(status_code=400, detail="只能使用当前竞速局内的对象")
    ingredient_a = db.get(GameObject, int(ingredient_ids[0]))
    ingredient_b = db.get(GameObject, int(ingredient_ids[1]))
    if ingredient_a is None or ingredient_b is None:
        raise HTTPException(status_code=404, detail="竞速材料不存在")

    result = await craft_objects(
        db,
        user,
        [int(ingredient_ids[0]), int(ingredient_ids[1])],
        operation,
        discovery_method="speedrun",
        cached_discovery_method="speedrun",
    )
    result_object = result["result"]
    next_inventory_ids = list(inventory_ids)
    if result_object is not None and int(result_object.id) not in next_inventory_ids:
        next_inventory_ids.append(int(result_object.id))
    after_hash = inventory_hash(next_inventory_ids)
    token_payload = {
        "v": SPEEDRUN_TOKEN_VERSION,
        "user_id": int(user.id),
        "step_index": int(step_index),
        "previous_token_hash": _token_digest(previous_step_token),
        "inventory_before_hash": before_hash,
        "inventory_after_hash": after_hash,
        "ingredient_ids": [int(ingredient_ids[0]), int(ingredient_ids[1])],
        "operation": operation,
        "success": result_object is not None,
        "result_object_id": int(result_object.id) if result_object is not None else None,
        "failure_reason": result["failure_reason"],
    }
    step_token = encode_speedrun_token(token_payload)
    return {
        **result,
        "ingredient_a": ingredient_a,
        "ingredient_b": ingredient_b,
        "step_index": step_index,
        "step_token": step_token,
        "inventory_object_ids": next_inventory_ids,
    }


def _history_step_from_payload(db: Session, payload: dict[str, Any]) -> dict[str, Any]:
    ingredient_ids = payload["ingredient_ids"]
    ingredient_a = db.get(GameObject, int(ingredient_ids[0]))
    ingredient_b = db.get(GameObject, int(ingredient_ids[1]))
    if ingredient_a is None or ingredient_b is None:
        raise HTTPException(status_code=400, detail="竞速记录中的材料不存在")
    result_obj = db.get(GameObject, int(payload["result_object_id"])) if payload.get("result_object_id") else None
    if payload.get("success") and result_obj is None:
        raise HTTPException(status_code=400, detail="竞速记录中的产物不存在")
    return {
        "step_index": int(payload["step_index"]),
        "operation": payload.get("operation", "add"),
        "ingredient_a": speedrun_object_snapshot(ingredient_a),
        "ingredient_b": speedrun_object_snapshot(ingredient_b),
        "success": bool(payload.get("success")),
        "result": speedrun_object_snapshot(result_obj) if result_obj else None,
        "failure_reason": payload.get("failure_reason"),
    }


def verify_speedrun_steps(
    db: Session,
    user: User,
    tokens: list[str],
) -> tuple[list[dict[str, Any]], set[int], int]:
    if not tokens:
        raise HTTPException(status_code=400, detail="缺少竞速步骤")
    if len(tokens) > SPEEDRUN_MAX_STEPS:
        raise HTTPException(status_code=400, detail="竞速最多 200 步")
    inventory_ids = initial_speedrun_object_ids(db, user)
    expected_hash = inventory_hash(inventory_ids)
    previous_token: str | None = None
    successful_result_ids: set[int] = set()
    history_steps: list[dict[str, Any]] = []
    for index, token in enumerate(tokens, start=1):
        payload = decode_speedrun_token(token)
        if int(payload.get("user_id") or 0) != int(user.id):
            raise HTTPException(status_code=400, detail="竞速步骤凭证不属于当前玩家")
        if int(payload.get("step_index") or 0) != index:
            raise HTTPException(status_code=400, detail="竞速步数不连续")
        if payload.get("previous_token_hash") != _token_digest(previous_token):
            raise HTTPException(status_code=400, detail="竞速步骤链不连续")
        if payload.get("inventory_before_hash") != expected_hash:
            raise HTTPException(status_code=400, detail="竞速对象清单校验失败")
        ingredient_ids = [int(item) for item in payload.get("ingredient_ids", [])]
        if len(ingredient_ids) != 2 or any(item not in set(inventory_ids) for item in ingredient_ids):
            raise HTTPException(status_code=400, detail="竞速材料不属于当时对象清单")
        result_object_id = payload.get("result_object_id")
        if payload.get("success") and result_object_id is not None:
            result_id = int(result_object_id)
            successful_result_ids.add(result_id)
            if result_id not in inventory_ids:
                inventory_ids.append(result_id)
        expected_hash = inventory_hash(inventory_ids)
        if payload.get("inventory_after_hash") != expected_hash:
            raise HTTPException(status_code=400, detail="竞速步骤产物清单校验失败")
        history_steps.append(_history_step_from_payload(db, payload))
        previous_token = token
    return history_steps, successful_result_ids, len(tokens)


def _record_payload(record: SpeedrunRecord) -> dict[str, Any]:
    try:
        result_snapshot = json.loads(record.result_snapshot_json)
    except json.JSONDecodeError:
        result_snapshot = {}
    try:
        steps = json.loads(record.steps_json)
    except json.JSONDecodeError:
        steps = []
    return {
        "id": record.id,
        "user_id": record.user_id,
        "nickname": record.user_nickname,
        "result_object": result_snapshot,
        "step_count": record.step_count,
        "challenge_count": record.challenge_count,
        "steps": steps if isinstance(steps, list) else [],
        "created_at": record.created_at,
        "updated_at": record.updated_at,
    }


def speedrun_record_payload(record: SpeedrunRecord) -> dict[str, Any]:
    return _record_payload(record)


def leaderboard_for_object(db: Session, user: User, object_id: int, limit: int = 10) -> dict[str, Any]:
    obj = db.get(GameObject, object_id)
    if obj is None:
        raise HTTPException(status_code=404, detail="竞速对象不存在")
    ensure_object_not_banned(obj, "查看竞速榜")
    records = db.scalars(
        select(SpeedrunRecord)
        .where(SpeedrunRecord.result_object_id == object_id)
        .order_by(SpeedrunRecord.step_count.asc(), SpeedrunRecord.updated_at.asc(), SpeedrunRecord.id.asc())
    ).all()
    total_challenge_count = sum(int(record.challenge_count or 0) for record in records)
    entries = []
    current_player = None
    for rank, record in enumerate(records, start=1):
        entry = {
            "rank": rank,
            "record_id": record.id,
            "user_id": record.user_id,
            "nickname": record.user_nickname,
            "step_count": record.step_count,
            "challenge_count": record.challenge_count,
            "updated_at": record.updated_at,
        }
        if rank <= limit:
            entries.append(entry)
        if record.user_id == user.id:
            current_player = entry
    return {
        "object": obj,
        "entries": entries,
        "current_player": current_player,
        "total_challenge_count": total_challenge_count,
        "challenger_count": len(records),
    }


def submit_speedrun(
    db: Session,
    user: User,
    *,
    result_object_id: int,
    tokens: list[str],
) -> tuple[SpeedrunRecord, bool]:
    initial_ids = set(initial_speedrun_object_ids(db, user))
    if result_object_id in initial_ids:
        raise HTTPException(status_code=400, detail="不能提交基础元素作为竞速结果")
    steps, successful_result_ids, step_count = verify_speedrun_steps(db, user, tokens)
    if result_object_id not in successful_result_ids:
        raise HTTPException(status_code=400, detail="只能提交当前竞速局成功产出的对象")
    result_obj = db.get(GameObject, result_object_id)
    if result_obj is None:
        raise HTTPException(status_code=404, detail="竞速结果对象不存在")
    ensure_object_not_banned(result_obj, "作为竞速结果")
    result_snapshot_json = _json_dumps(speedrun_object_snapshot(result_obj))
    steps_json = _json_dumps(steps)
    record = db.scalar(
        select(SpeedrunRecord).where(
            SpeedrunRecord.user_id == user.id,
            SpeedrunRecord.result_object_id == result_object_id,
        )
    )
    now = utcnow()
    improved = False
    if record is None:
        record = SpeedrunRecord(
            user_id=user.id,
            user_nickname=user.nickname,
            result_object_id=result_object_id,
            result_snapshot_json=result_snapshot_json,
            step_count=step_count,
            challenge_count=1,
            steps_json=steps_json,
            created_at=now,
            updated_at=now,
        )
        db.add(record)
        improved = True
    else:
        best_updated_at = record.updated_at
        record.user_nickname = user.nickname
        record.challenge_count = int(record.challenge_count or 0) + 1
        if step_count < int(record.step_count):
            record.result_snapshot_json = result_snapshot_json
            record.step_count = step_count
            record.steps_json = steps_json
            record.updated_at = now
            improved = True
        else:
            record.updated_at = best_updated_at
    db.flush()
    return record, improved


def speedrun_record_by_id(db: Session, user: User, record_id: int) -> SpeedrunRecord:
    record = db.get(SpeedrunRecord, record_id)
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="竞速记录不存在")
    return record


def speedrun_record_count(db: Session) -> int:
    return db.scalar(select(func.count(SpeedrunRecord.id))) or 0
