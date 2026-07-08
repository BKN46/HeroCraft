from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import session_scope
from ..models import AdminAudit, Battle, BattleBalanceAdjustment, GameObject
from .backgrounds import BACKGROUND_LEVELS, infer_creature_background, infer_equipment_background
from .llm import LLMBalanceReviewResult, TimedResult, generate_balance_review
from .metrics import increment
from .runtime_logging import log_event, log_exception_event

AUTO_BALANCE_SOFT_ADJUST_ACTION = "auto_balance_soft_adjust"
AUTO_BALANCE_OBJECT_ADJUST_ACTION = "auto_balance_object_adjust"
AUTO_BALANCE_BACKGROUND_CORRECTION_ACTION = "auto_balance_background_correction"
AUTO_BALANCE_REVIEW_FAILED_ACTION = "auto_balance_review_failed"
ACTIVE_BALANCE_STATUS = "active"
RANKED_BATTLE_TYPE = "ranked"


@dataclass
class BalanceTargetStats:
    target_key: str
    target_type: str
    name: str
    detail: dict[str, Any]
    appearances: int = 0
    wins: int = 0
    opponent_ids: set[int] = field(default_factory=set)
    modes: set[str] = field(default_factory=set)
    background_pools: set[str] = field(default_factory=set)

    @property
    def win_rate(self) -> float:
        return self.wins / self.appearances if self.appearances else 0.0

    def record(self, *, won: bool, opponent_id: int, mode: str, background_pool: str | None) -> None:
        self.appearances += 1
        if won:
            self.wins += 1
        self.opponent_ids.add(int(opponent_id))
        self.modes.add(str(mode))
        if background_pool:
            self.background_pools.add(str(background_pool))

    def to_candidate(self) -> dict[str, Any]:
        return {
            "target_key": self.target_key,
            "target_type": self.target_type,
            "name": self.name,
            "appearances": self.appearances,
            "wins": self.wins,
            "losses": self.appearances - self.wins,
            "win_rate": round(self.win_rate, 4),
            "distinct_opponents": len(self.opponent_ids),
            "modes": sorted(self.modes),
            "background_pools": sorted(self.background_pools),
            "detail": self.detail,
        }


@dataclass(frozen=True)
class BalanceTargetRecord:
    target_key: str
    target_type: str
    name: str
    detail: dict[str, Any]


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def creature_target_key(object_id: int) -> str:
    return f"creature:{int(object_id)}"


def equipment_target_key(object_id: int) -> str:
    return f"equipment:{int(object_id)}"


def config_target_key(creature_id: int, equipment_ids: Iterable[int]) -> str:
    equipment_part = ",".join(str(item) for item in sorted({int(item) for item in equipment_ids}))
    return f"config:{int(creature_id)}|{equipment_part}"


def target_type_from_key(target_key: str) -> str:
    if ":" not in target_key:
        return ""
    return target_key.split(":", 1)[0]


def _target_object_id(target_key: str) -> int | None:
    target_type = target_type_from_key(target_key)
    if target_type not in {"creature", "equipment"}:
        return None
    try:
        return int(target_key.split(":", 1)[1])
    except (TypeError, ValueError):
        return None


def _loads_snapshot(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _int_id(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _compact_object(snapshot: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": snapshot.get("id"),
        "name": snapshot.get("name"),
        "type": snapshot.get("type"),
        "background": snapshot.get("background"),
        "description": snapshot.get("description"),
        "character_summary": snapshot.get("character_summary"),
        "specialty": snapshot.get("specialty"),
        "weakness": snapshot.get("weakness"),
    }


def _record_stat(
    stats: dict[str, BalanceTargetStats],
    *,
    target_key: str,
    target_type: str,
    name: str,
    detail: dict[str, Any],
    won: bool,
    opponent_id: int,
    mode: str,
    background_pool: str | None,
) -> None:
    stat = stats.get(target_key)
    if stat is None:
        stat = BalanceTargetStats(
            target_key=target_key,
            target_type=target_type,
            name=name,
            detail=detail,
        )
        stats[target_key] = stat
    stat.record(won=won, opponent_id=opponent_id, mode=mode, background_pool=background_pool)


def _target_records_from_snapshot(snapshot: dict[str, Any]) -> dict[str, list[BalanceTargetRecord]]:
    records: dict[str, list[BalanceTargetRecord]] = {}

    def add(record: BalanceTargetRecord) -> None:
        records.setdefault(record.target_key, []).append(record)

    for member in snapshot.get("members", []):
        if not isinstance(member, dict):
            continue
        character = member.get("character") if isinstance(member.get("character"), dict) else {}
        character_id = _int_id(character.get("id"))
        if character_id is None:
            continue
        character_name = str(character.get("name") or f"生物{character_id}")
        add(
            BalanceTargetRecord(
                target_key=creature_target_key(character_id),
                target_type="creature",
                name=character_name,
                detail={"object": _compact_object(character)},
            )
        )

        equipment_snapshots = [
            item
            for item in member.get("equipment", [])
            if isinstance(item, dict) and _int_id(item.get("id")) is not None
        ]
        equipment_ids = [_int_id(item.get("id")) for item in equipment_snapshots]
        clean_equipment_ids = [item for item in equipment_ids if item is not None]
        for equipment in equipment_snapshots:
            equipment_id = _int_id(equipment.get("id"))
            if equipment_id is None:
                continue
            equipment_name = str(equipment.get("name") or f"装备{equipment_id}")
            add(
                BalanceTargetRecord(
                    target_key=equipment_target_key(equipment_id),
                    target_type="equipment",
                    name=equipment_name,
                    detail={"object": _compact_object(equipment), "paired_character": _compact_object(character)},
                )
            )
        if clean_equipment_ids:
            equipment_names = [str(item.get("name") or "") for item in equipment_snapshots]
            config_name = f"{character_name}+{'+'.join(name for name in equipment_names if name)}"
            add(
                BalanceTargetRecord(
                    target_key=config_target_key(character_id, clean_equipment_ids),
                    target_type="config",
                    name=config_name,
                    detail={
                        "character": _compact_object(character),
                        "equipment": [_compact_object(item) for item in equipment_snapshots],
                    },
                )
            )
    return records


def _record_target_records(
    stats: dict[str, BalanceTargetStats],
    *,
    records: dict[str, list[BalanceTargetRecord]],
    excluded_target_keys: set[str],
    won: bool,
    opponent_id: int,
    mode: str,
    background_pool: str | None,
) -> None:
    for target_key, target_records in records.items():
        if target_key in excluded_target_keys:
            continue
        for record in target_records:
            _record_stat(
                stats,
                target_key=record.target_key,
                target_type=record.target_type,
                name=record.name,
                detail=record.detail,
                won=won,
                opponent_id=opponent_id,
                mode=mode,
                background_pool=background_pool,
            )


def battle_is_ranked_with_elo(battle: Battle) -> bool:
    return (
        battle.battle_type == RANKED_BATTLE_TYPE
        and battle.attacker_elo_before is not None
        and battle.defender_elo_before is not None
    )


def collect_balance_stats(battles: Iterable[Battle]) -> dict[str, BalanceTargetStats]:
    stats: dict[str, BalanceTargetStats] = {}
    for battle in battles:
        if not battle_is_ranked_with_elo(battle):
            continue
        if battle.winner_user_id == battle.attacker_id:
            attacker_won = True
        elif battle.winner_user_id == battle.defender_id:
            attacker_won = False
        else:
            continue
        attacker_snapshot = _loads_snapshot(battle.attacker_snapshot)
        defender_snapshot = _loads_snapshot(battle.defender_snapshot)
        attacker_records = _target_records_from_snapshot(attacker_snapshot)
        defender_records = _target_records_from_snapshot(defender_snapshot)
        mirrored_target_keys = set(attacker_records) & set(defender_records)
        _record_target_records(
            stats,
            records=attacker_records,
            excluded_target_keys=mirrored_target_keys,
            won=attacker_won,
            opponent_id=battle.defender_id,
            mode=battle.mode,
            background_pool=battle.background_pool,
        )
        _record_target_records(
            stats,
            records=defender_records,
            excluded_target_keys=mirrored_target_keys,
            won=not attacker_won,
            opponent_id=battle.attacker_id,
            mode=battle.mode,
            background_pool=battle.background_pool,
        )
    return stats


def stats_to_candidates(
    stats: dict[str, BalanceTargetStats],
    *,
    min_appearances: int,
    min_distinct_opponents: int,
    win_rate_threshold: float,
    max_candidates: int,
) -> list[dict[str, Any]]:
    candidates = [
        stat.to_candidate()
        for stat in stats.values()
        if stat.appearances >= min_appearances
        and len(stat.opponent_ids) >= min_distinct_opponents
        and stat.win_rate > win_rate_threshold
    ]
    candidates.sort(key=lambda item: (float(item["win_rate"]), int(item["appearances"])), reverse=True)
    return candidates[:max_candidates]


def _config_target_object_refs(target_key: str) -> list[tuple[str, int]]:
    try:
        payload = target_key.split(":", 1)[1]
        creature_part, equipment_part = payload.split("|", 1)
        refs: list[tuple[str, int]] = [("creature", int(creature_part))]
        for item in equipment_part.split(","):
            if item.strip():
                refs.append(("equipment", int(item)))
        return refs
    except (IndexError, TypeError, ValueError):
        return []


def _candidate_object_refs(candidate: dict[str, Any]) -> list[tuple[str, int]]:
    target_key = str(candidate.get("target_key") or "")
    target_type = str(candidate.get("target_type") or target_type_from_key(target_key))
    if target_type in {"creature", "equipment"}:
        object_id = _target_object_id(target_key)
        return [(target_type, object_id)] if object_id is not None else []
    if target_type == "config":
        return _config_target_object_refs(target_key)
    return []


def _equipment_background_correction_allowed(old_background: str | None, new_background: str) -> bool:
    if new_background not in BACKGROUND_LEVELS or new_background == old_background:
        return False
    if old_background not in BACKGROUND_LEVELS:
        return True
    if old_background == "历史" and new_background == "现实":
        return True
    if new_background in {"幻想", "神话"}:
        return BACKGROUND_LEVELS[new_background] > BACKGROUND_LEVELS.get(old_background, -1)
    return False


def _background_correction_for_object(obj: GameObject) -> tuple[str, str] | None:
    old_background = obj.background
    if obj.type == "creature":
        inferred = infer_creature_background(obj)
        if inferred is None or inferred == old_background:
            return None
        if BACKGROUND_LEVELS[inferred] <= BACKGROUND_LEVELS.get(str(old_background), -1):
            return None
        return inferred, "自动平衡候选触发审查，发现生物背景明显低估，提升到更符合画风的背景池。"
    if obj.type == "equipment":
        inferred = infer_equipment_background(obj)
        if not _equipment_background_correction_allowed(old_background, inferred):
            return None
        if old_background == "历史" and inferred == "现实":
            reason = "自动平衡候选触发审查，近现代或现役现实装备不应归入历史装备，改为现实。"
        else:
            reason = "自动平衡候选触发审查，装备画风明显高于原背景，改为更符合裁决降权的背景。"
        return inferred, reason
    return None


def _apply_candidate_background_corrections(
    db: Session,
    candidates: list[dict[str, Any]],
    *,
    window_start: datetime,
    window_end: datetime,
    now: datetime,
) -> None:
    if not candidates:
        return
    corrected_by_object_id: dict[int, dict[str, Any]] = {}
    for candidate in candidates:
        candidate_corrections: list[dict[str, Any]] = []
        seen_refs: set[tuple[str, int]] = set()
        for expected_type, object_id in _candidate_object_refs(candidate):
            ref = (expected_type, object_id)
            if ref in seen_refs:
                continue
            seen_refs.add(ref)
            if object_id in corrected_by_object_id:
                candidate_corrections.append(corrected_by_object_id[object_id])
                continue
            obj = db.get(GameObject, object_id)
            if obj is None or obj.type != expected_type:
                continue
            correction = _background_correction_for_object(obj)
            if correction is None:
                continue
            new_background, reason = correction
            old_background = obj.background
            obj.background = new_background
            detail = {
                "object_id": obj.id,
                "name": obj.name,
                "type": obj.type,
                "old_background": old_background,
                "new_background": new_background,
                "trigger_target_key": candidate.get("target_key"),
                "trigger_target_type": candidate.get("target_type"),
                "reason": reason,
                "source_window_start": window_start.isoformat(),
                "source_window_end": window_end.isoformat(),
                "corrected_at": now.isoformat(),
            }
            _audit(
                db,
                action=AUTO_BALANCE_BACKGROUND_CORRECTION_ACTION,
                target=f"object:{obj.id}",
                detail=detail,
            )
            log_event(
                logging.INFO,
                "auto_balance.background_corrected",
                object_id=obj.id,
                name=obj.name,
                old_background=old_background,
                new_background=new_background,
                trigger_target_key=candidate.get("target_key"),
            )
            corrected_by_object_id[int(obj.id)] = detail
            candidate_corrections.append(detail)
        if candidate_corrections:
            candidate["background_corrections"] = candidate_corrections


def _attach_existing_adjustment_context(db: Session, candidates: list[dict[str, Any]], now: datetime) -> None:
    if not candidates:
        return
    keys = [str(item["target_key"]) for item in candidates]
    rows = db.scalars(
        select(BattleBalanceAdjustment).where(BattleBalanceAdjustment.target_key.in_(keys))
    ).all()
    row_by_key = {row.target_key: row for row in rows}
    ttl = timedelta(seconds=settings.auto_balance_note_ttl_seconds)
    cooldown = timedelta(seconds=settings.auto_balance_object_cooldown_seconds)
    for candidate in candidates:
        row = row_by_key.get(str(candidate["target_key"]))
        existing_flags = 0
        object_cooldown = False
        if row is not None:
            last_flagged_at = _as_utc(row.last_flagged_at)
            if last_flagged_at and now - last_flagged_at <= ttl:
                existing_flags = row.hit_count
            object_adjusted_at = _as_utc(row.object_adjusted_at)
            object_cooldown = bool(object_adjusted_at and now - object_adjusted_at <= cooldown)
        candidate["existing_flags"] = existing_flags
        candidate["object_adjustment_in_cooldown"] = object_cooldown


def build_balance_candidates(db: Session, now: datetime | None = None) -> tuple[list[dict[str, Any]], datetime, datetime, int]:
    window_end = now or _utcnow()
    window_start = window_end - timedelta(seconds=settings.auto_balance_window_seconds)
    battles = db.scalars(
        select(Battle).where(
            Battle.created_at >= window_start,
            Battle.created_at <= window_end,
            Battle.battle_type == RANKED_BATTLE_TYPE,
            Battle.attacker_elo_before.is_not(None),
            Battle.defender_elo_before.is_not(None),
        )
    ).all()
    stats = collect_balance_stats(battles)
    threshold = min(max(settings.auto_balance_win_rate_threshold, 0.0), 1.0)
    candidates = stats_to_candidates(
        stats,
        min_appearances=settings.auto_balance_min_appearances,
        min_distinct_opponents=settings.auto_balance_min_distinct_opponents,
        win_rate_threshold=threshold,
        max_candidates=settings.auto_balance_max_candidates,
    )
    _apply_candidate_background_corrections(
        db,
        candidates,
        window_start=window_start,
        window_end=window_end,
        now=window_end,
    )
    _attach_existing_adjustment_context(db, candidates, window_end)
    return candidates, window_start, window_end, len(battles)


def active_balance_adjustments_for_member(
    db: Session,
    character_id: int,
    equipment_ids: Iterable[int],
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    clean_equipment_ids = [int(item) for item in equipment_ids]
    keys = [creature_target_key(character_id)]
    keys.extend(equipment_target_key(item) for item in sorted(set(clean_equipment_ids)))
    if clean_equipment_ids:
        keys.append(config_target_key(character_id, clean_equipment_ids))
    checked_at = now or _utcnow()
    rows = db.scalars(
        select(BattleBalanceAdjustment).where(
            BattleBalanceAdjustment.target_key.in_(keys),
            BattleBalanceAdjustment.status == ACTIVE_BALANCE_STATUS,
            BattleBalanceAdjustment.expires_at > checked_at,
        )
    ).all()
    row_by_key = {row.target_key: row for row in rows}
    return [
        {
            "target_key": row.target_key,
            "target_type": row.target_type,
            "adjustment_note": row.adjustment_note,
            "reason": row.reason,
            "expires_at": row.expires_at.isoformat(),
        }
        for key in keys
        if (row := row_by_key.get(key)) is not None
    ]


def _audit(db: Session, *, action: str, target: str, detail: dict[str, Any]) -> None:
    db.add(
        AdminAudit(
            admin_user_id=None,
            action=action,
            target=target[:120],
            detail_json=json.dumps(detail, ensure_ascii=False, sort_keys=True, default=str),
        )
    )


def _upsert_adjustment(
    db: Session,
    *,
    candidate: dict[str, Any],
    decision: Any,
    raw_response: str,
    window_start: datetime,
    window_end: datetime,
    now: datetime,
) -> BattleBalanceAdjustment:
    target_key = str(candidate["target_key"])
    row = db.scalar(select(BattleBalanceAdjustment).where(BattleBalanceAdjustment.target_key == target_key))
    expires_at = now + timedelta(seconds=settings.auto_balance_note_ttl_seconds)
    previous_flagged_at = _as_utc(row.last_flagged_at) if row else None
    if row is None:
        row = BattleBalanceAdjustment(
            target_type=str(candidate["target_type"]),
            target_key=target_key,
            status=ACTIVE_BALANCE_STATUS,
            last_decision=decision.decision,
            adjustment_note=decision.adjustment_note or "",
            reason=decision.reason,
            hit_count=0,
            last_stats_json="{}",
            expires_at=expires_at,
            created_at=now,
            updated_at=now,
        )
        db.add(row)
    if previous_flagged_at and now - previous_flagged_at <= timedelta(seconds=settings.auto_balance_note_ttl_seconds):
        row.hit_count += 1
    else:
        row.hit_count = 1
    row.target_type = str(candidate["target_type"])
    row.status = ACTIVE_BALANCE_STATUS
    row.last_decision = decision.decision
    row.adjustment_note = decision.adjustment_note or ""
    row.reason = decision.reason
    row.last_stats_json = json.dumps(candidate, ensure_ascii=False, sort_keys=True, default=str)
    row.llm_raw_response = raw_response
    row.source_window_start = window_start
    row.source_window_end = window_end
    row.last_flagged_at = now
    row.expires_at = expires_at
    row.updated_at = now
    return row


def _object_adjustment_in_cooldown(row: BattleBalanceAdjustment, now: datetime) -> bool:
    adjusted_at = _as_utc(row.object_adjusted_at)
    if adjusted_at is None:
        return False
    return now - adjusted_at <= timedelta(seconds=settings.auto_balance_object_cooldown_seconds)


def _apply_object_adjustment(
    db: Session,
    *,
    row: BattleBalanceAdjustment,
    decision: Any,
    candidate: dict[str, Any],
    now: datetime,
) -> bool:
    object_id = _target_object_id(row.target_key)
    if object_id is None or row.target_type not in {"creature", "equipment"}:
        return False
    obj = db.get(GameObject, object_id)
    if obj is None or obj.type != row.target_type:
        return False
    if _object_adjustment_in_cooldown(row, now):
        return False
    old_specialty = obj.specialty
    old_weakness = obj.weakness
    obj.specialty = decision.new_specialty
    obj.weakness = decision.new_weakness
    row.object_adjusted_at = now
    row.updated_at = now
    _audit(
        db,
        action=AUTO_BALANCE_OBJECT_ADJUST_ACTION,
        target=f"object:{obj.id}",
        detail={
            "target_key": row.target_key,
            "target_type": row.target_type,
            "object_id": obj.id,
            "name": obj.name,
            "old_specialty": old_specialty,
            "new_specialty": obj.specialty,
            "old_weakness": old_weakness,
            "new_weakness": obj.weakness,
            "hit_count": row.hit_count,
            "reason": decision.reason,
            "stats": candidate,
        },
    )
    return True


def apply_balance_review(
    db: Session,
    *,
    candidates: list[dict[str, Any]],
    result: LLMBalanceReviewResult,
    raw_response: str,
    window_start: datetime,
    window_end: datetime,
    now: datetime | None = None,
) -> dict[str, int]:
    checked_at = now or _utcnow()
    result.validate_for_candidates(candidates)
    candidate_by_key = {str(item["target_key"]): item for item in candidates}
    applied = 0
    soft_adjusted = 0
    object_adjusted = 0
    watched = 0
    ignored = 0
    for decision in result.decisions:
        candidate = candidate_by_key[decision.target_key]
        if decision.decision == "ignore":
            ignored += 1
            continue
        if decision.decision == "watch":
            watched += 1
            continue
        if applied >= settings.auto_balance_max_adjustments:
            continue
        row = _upsert_adjustment(
            db,
            candidate=candidate,
            decision=decision,
            raw_response=raw_response,
            window_start=window_start,
            window_end=window_end,
            now=checked_at,
        )
        _audit(
            db,
            action=AUTO_BALANCE_SOFT_ADJUST_ACTION,
            target=f"balance:{row.target_key}",
            detail={
                "target_key": row.target_key,
                "target_type": row.target_type,
                "decision": decision.decision,
                "reason": decision.reason,
                "adjustment_note": decision.adjustment_note,
                "hit_count": row.hit_count,
                "expires_at": row.expires_at.isoformat(),
                "stats": candidate,
            },
        )
        applied += 1
        soft_adjusted += 1
        if (
            decision.decision == "object_adjust"
            and row.target_type in {"creature", "equipment"}
            and row.hit_count >= settings.auto_balance_escalation_flags
        ):
            if _apply_object_adjustment(
                db,
                row=row,
                decision=decision,
                candidate=candidate,
                now=checked_at,
            ):
                object_adjusted += 1
    return {
        "applied": applied,
        "soft_adjusted": soft_adjusted,
        "object_adjusted": object_adjusted,
        "watched": watched,
        "ignored": ignored,
    }


def _run_async_review(candidates: list[dict[str, Any]]) -> TimedResult:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(
            generate_balance_review(
                candidates,
                source="task",
                context={"trigger": "auto_balance", "candidate_count": len(candidates)},
            )
        )
    raise RuntimeError("auto balance review cannot be run synchronously inside an active event loop")


def _audit_review_failure(candidates: list[dict[str, Any]], exc: BaseException) -> None:
    with session_scope() as db:
        _audit(
            db,
            action=AUTO_BALANCE_REVIEW_FAILED_ACTION,
            target="auto_balance",
            detail={
                "candidate_count": len(candidates),
                "error_type": type(exc).__name__,
                "failure_reason": str(exc),
                "candidate_keys": [item.get("target_key") for item in candidates],
            },
        )


def run_auto_balance_once(now: datetime | None = None) -> dict[str, Any]:
    checked_at = now or _utcnow()
    with session_scope() as db:
        candidates, window_start, window_end, battle_count = build_balance_candidates(db, checked_at)
    if not candidates:
        increment("tasks.auto_balance.success")
        log_event(
            logging.INFO,
            "task.auto_balance",
            candidate_count=0,
            battle_count=battle_count,
            window_start=window_start.isoformat(),
            window_end=window_end.isoformat(),
        )
        return {"candidate_count": 0, "battle_count": battle_count, "applied": 0}

    try:
        timed = _run_async_review(candidates)
    except Exception as exc:
        increment("tasks.auto_balance.failures")
        _audit_review_failure(candidates, exc)
        log_exception_event(
            "task.auto_balance_review_failed",
            exc,
            candidate_count=len(candidates),
            battle_count=battle_count,
        )
        return {"candidate_count": len(candidates), "battle_count": battle_count, "applied": 0, "failed": True}

    assert isinstance(timed.data, LLMBalanceReviewResult)
    with session_scope() as db:
        counts = apply_balance_review(
            db,
            candidates=candidates,
            result=timed.data,
            raw_response=timed.raw,
            window_start=window_start,
            window_end=window_end,
            now=checked_at,
        )
    increment("tasks.auto_balance.success")
    log_event(
        logging.INFO,
        "task.auto_balance",
        candidate_count=len(candidates),
        battle_count=battle_count,
        latency_ms=timed.latency_ms,
        **counts,
    )
    return {"candidate_count": len(candidates), "battle_count": battle_count, **counts}
