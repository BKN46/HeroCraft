from __future__ import annotations

import asyncio
import json
import logging
from contextlib import asynccontextmanager
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import release_connection
from ..models import DailyContest, DailyContestSubmission, GameObject, User, utcnow
from .battle import object_snapshot
from .bitmap import has_object
from .llm import (
    DailyContestJudgmentValidationError,
    LLMDailyContestJudgment,
    LLMDailyContestTheme,
    generate_daily_contest_theme,
    judge_daily_contest_submission,
    llm_failure_public_message,
)
from .language import validate_simplified_chinese_text
from .metrics import increment
from .object_bans import ensure_object_not_banned
from .runtime_logging import log_event, log_exception_event

DAILY_CONTEST_TZ = ZoneInfo("Asia/Shanghai")
DAILY_CONTEST_SUBMISSION_LIMIT = 3
DAILY_CONTEST_LEADERBOARD_SIZE = 5

_contest_locks: dict[str, asyncio.Lock] = {}
_contest_locks_guard = asyncio.Lock()


async def _get_contest_lock(key: str) -> asyncio.Lock:
    async with _contest_locks_guard:
        lock = _contest_locks.get(key)
        if lock is None:
            lock = asyncio.Lock()
            _contest_locks[key] = lock
        return lock


@asynccontextmanager
async def _locked_contest(key: str):
    lock = await _get_contest_lock(key)
    await lock.acquire()
    try:
        yield
    finally:
        lock.release()


def today_contest_date(now: datetime | None = None) -> date:
    current = now or datetime.now(DAILY_CONTEST_TZ)
    if current.tzinfo is None:
        current = current.replace(tzinfo=DAILY_CONTEST_TZ)
    return current.astimezone(DAILY_CONTEST_TZ).date()


def _constraints(contest: DailyContest) -> list[str]:
    try:
        value = json.loads(contest.constraints_json)
    except json.JSONDecodeError:
        return []
    return value if isinstance(value, list) else []


def contest_payload(contest: DailyContest) -> dict[str, Any]:
    return {
        "id": contest.id,
        "contest_date": contest.contest_date.isoformat(),
        "title": contest.title,
        "description": contest.description,
        "judging_goal": contest.judging_goal,
        "constraints": _constraints(contest),
        "reward_status": contest.reward_status,
        "created_at": contest.created_at.isoformat(),
    }


def _object_payload(snapshot: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": int(snapshot["id"]),
        "name": str(snapshot["name"]),
        "emoji": str(snapshot["emoji"]),
        "type": str(snapshot["type"]),
        "description": snapshot.get("description"),
        "background": snapshot.get("background"),
        "is_banned": bool(snapshot.get("is_banned")),
    }


def _submission_snapshot(submission: DailyContestSubmission) -> dict[str, Any]:
    try:
        snapshot = json.loads(submission.object_snapshot_json)
    except json.JSONDecodeError:
        snapshot = {}
    return snapshot if isinstance(snapshot, dict) else {}


def submission_payload(submission: DailyContestSubmission) -> dict[str, Any]:
    try:
        comparison = json.loads(submission.comparison_json)
    except json.JSONDecodeError:
        comparison = []
    if not isinstance(comparison, list):
        comparison = []
    return {
        "id": submission.id,
        "object": _object_payload(_submission_snapshot(submission)),
        "eligible": submission.eligible,
        "entered_leaderboard": submission.entered_leaderboard,
        "final_rank": submission.final_rank,
        "judge_comment": submission.judge_comment,
        "comparison": [str(item) for item in comparison],
        "created_at": submission.created_at,
    }


def leaderboard_entry_payload(submission: DailyContestSubmission) -> dict[str, Any]:
    return {
        "rank": submission.final_rank or 0,
        "submission_id": submission.id,
        "user_id": submission.user_id,
        "nickname": submission.user_nickname,
        "object": _object_payload(_submission_snapshot(submission)),
        "judge_comment": submission.judge_comment,
        "created_at": submission.created_at,
    }


def current_leaderboard(db: Session, contest_id: int) -> list[DailyContestSubmission]:
    return db.scalars(
        select(DailyContestSubmission)
        .where(
            DailyContestSubmission.contest_id == contest_id,
            DailyContestSubmission.entered_leaderboard.is_(True),
        )
        .order_by(DailyContestSubmission.final_rank.asc(), DailyContestSubmission.id.asc())
        .limit(DAILY_CONTEST_LEADERBOARD_SIZE)
    ).all()


def user_submission_count(db: Session, contest_id: int, user_id: int) -> int:
    return db.scalar(
        select(func.count(DailyContestSubmission.id)).where(
            DailyContestSubmission.contest_id == contest_id,
            DailyContestSubmission.user_id == user_id,
        )
    ) or 0


def object_submission_exists(db: Session, contest_id: int, object_id: int) -> bool:
    return (
        db.scalar(
            select(DailyContestSubmission.id)
            .where(
                DailyContestSubmission.contest_id == contest_id,
                DailyContestSubmission.object_id == object_id,
            )
            .limit(1)
        )
        is not None
    )


def _snapshot_name_matches(snapshot_json: str, object_name: str) -> bool:
    try:
        snapshot = json.loads(snapshot_json)
    except json.JSONDecodeError:
        return False
    if not isinstance(snapshot, dict):
        return False
    return str(snapshot.get("name") or "").strip() == object_name.strip()


def object_name_submission_exists(db: Session, contest_id: int, object_name: str) -> bool:
    normalized_name = object_name.strip()
    if not normalized_name:
        return False
    submissions = db.scalars(
        select(DailyContestSubmission.object_snapshot_json).where(
            DailyContestSubmission.contest_id == contest_id,
        )
    ).all()
    return any(_snapshot_name_matches(snapshot_json, normalized_name) for snapshot_json in submissions)


def my_submissions(db: Session, contest_id: int, user_id: int) -> list[DailyContestSubmission]:
    return db.scalars(
        select(DailyContestSubmission)
        .where(DailyContestSubmission.contest_id == contest_id, DailyContestSubmission.user_id == user_id)
        .order_by(DailyContestSubmission.id.desc())
    ).all()


async def ensure_daily_contest(db: Session, contest_date: date | None = None) -> DailyContest:
    target_date = contest_date or today_contest_date()
    contest = db.scalar(select(DailyContest).where(DailyContest.contest_date == target_date))
    if contest is not None:
        return contest
    release_connection(db, commit=False)
    async with _locked_contest(f"theme:{target_date.isoformat()}"):
        contest = db.scalar(select(DailyContest).where(DailyContest.contest_date == target_date))
        if contest is not None:
            return contest
        release_connection(db, commit=False)
        try:
            timed = await generate_daily_contest_theme(
                target_date.isoformat(),
                source="system",
                context={"trigger": "ensure_daily_contest"},
            )
        except RuntimeError as exc:
            db.rollback()
            increment("daily_contest.theme.errors")
            log_exception_event("daily_contest.theme_failed", exc, contest_date=target_date.isoformat())
            raise HTTPException(
                status_code=502,
                detail=llm_failure_public_message(exc, "日赛主题生成暂时失败，请稍后重试"),
            ) from exc
        contest = db.scalar(select(DailyContest).where(DailyContest.contest_date == target_date))
        if contest is not None:
            return contest
        theme = timed.data
        assert isinstance(theme, LLMDailyContestTheme)
        now = utcnow()
        contest = DailyContest(
            contest_date=target_date,
            title=theme.title,
            description=theme.description,
            judging_goal=theme.judging_goal,
            constraints_json=json.dumps(theme.constraints, ensure_ascii=False),
            llm_raw_response=timed.raw,
            llm_latency_ms=timed.latency_ms,
            created_at=now,
            updated_at=now,
        )
        db.add(contest)
        db.commit()
        db.refresh(contest)
        log_event(logging.INFO, "daily_contest.theme_created", contest_id=contest.id, contest_date=target_date.isoformat())
        return contest


def daily_contest_response(db: Session, contest: DailyContest, user_id: int) -> dict[str, Any]:
    submitted = user_submission_count(db, contest.id, user_id)
    return {
        "contest": contest_payload(contest),
        "leaderboard": [leaderboard_entry_payload(item) for item in current_leaderboard(db, contest.id)],
        "my_remaining_submissions": max(0, DAILY_CONTEST_SUBMISSION_LIMIT - submitted),
        "my_submission_limit": DAILY_CONTEST_SUBMISSION_LIMIT,
        "my_submissions": [submission_payload(item) for item in my_submissions(db, contest.id, user_id)],
    }


def _candidate_prompt_payload(object_id: int, obj: GameObject) -> dict[str, Any]:
    return {
        "submission_id": object_id,
        "object": object_snapshot(obj),
    }


def _leaderboard_prompt_payload(submission: DailyContestSubmission) -> dict[str, Any]:
    return {
        "submission_id": submission.id,
        "user_id": submission.user_id,
        "nickname": submission.user_nickname,
        "object": _submission_snapshot(submission),
        "judge_comment": submission.judge_comment,
    }


def _theme_prompt_payload(contest: DailyContest) -> dict[str, Any]:
    return {
        "contest_date": contest.contest_date.isoformat(),
        "title": contest.title,
        "description": contest.description,
        "judging_goal": contest.judging_goal,
        "constraints": _constraints(contest),
    }


def _ordered_ranked_ids(judgment: LLMDailyContestJudgment, current_ids: list[int], candidate_temp_id: int) -> list[int]:
    ordered = list(judgment.ranked_submission_ids)
    if not judgment.eligible:
        ordered = current_ids
    for current_id in current_ids:
        if current_id not in ordered:
            ordered.append(current_id)
    if judgment.eligible and candidate_temp_id not in ordered:
        ordered.append(candidate_temp_id)
    return ordered


def _ranked_for_single_best_per_user(
    ordered_ids: list[int],
    id_to_submission: dict[int, DailyContestSubmission],
    candidate_temp_id: int,
    user_id: int,
) -> list[int]:
    ranked: list[int] = []
    seen_users: set[int] = set()
    for submission_id in ordered_ids:
        owner_id = user_id if submission_id == candidate_temp_id else id_to_submission[submission_id].user_id
        if owner_id in seen_users:
            continue
        ranked.append(submission_id)
        seen_users.add(owner_id)
        if len(ranked) >= DAILY_CONTEST_LEADERBOARD_SIZE:
            break
    return ranked


async def submit_daily_contest_object(db: Session, user: User, object_id: int) -> dict[str, Any]:
    user_id = user.id
    user_nickname = user.nickname
    contest = await ensure_daily_contest(db)
    contest_id = contest.id
    if not has_object(db, user_id, object_id):
        raise HTTPException(status_code=403, detail="只能提交自己已发现的对象")
    obj = db.get(GameObject, object_id)
    if obj is None:
        raise HTTPException(status_code=404, detail="对象不存在")
    ensure_object_not_banned(obj, "提交日赛")
    object_snapshot_json = json.dumps(object_snapshot(obj), ensure_ascii=False)
    candidate_payload = _candidate_prompt_payload(-(object_id * 1000 + user_id), obj)

    async with _locked_contest(f"submit:{contest_id}"):
        for attempt in range(2):
            contest = db.get(DailyContest, contest_id)
            if contest is None:
                raise HTTPException(status_code=404, detail="日赛不存在")
            db.refresh(contest)
            if object_submission_exists(db, contest.id, object_id) or object_name_submission_exists(db, contest.id, obj.name):
                raise HTTPException(status_code=409, detail="这个对象今天已经提交过日赛")
            submitted = user_submission_count(db, contest.id, user_id)
            if submitted >= DAILY_CONTEST_SUBMISSION_LIMIT:
                raise HTTPException(status_code=429, detail="今日日赛提交次数已用完")

            leaderboard = current_leaderboard(db, contest.id)
            version_before = contest.leaderboard_version
            candidate_temp_id = -(object_id * 1000 + user_id)
            contest_prompt = _theme_prompt_payload(contest)
            leaderboard_prompt = [_leaderboard_prompt_payload(item) for item in leaderboard]
            db.expunge(contest)
            for item in leaderboard:
                db.expunge(item)
            release_connection(db, commit=False)
            try:
                timed = await judge_daily_contest_submission(
                    contest_prompt,
                    candidate_payload,
                    leaderboard_prompt,
                    user_id=user_id,
                    source="player",
                    context={
                        "contest_id": contest_id,
                        "object_id": object_id,
                        "leaderboard_version": version_before,
                    },
                )
            except DailyContestJudgmentValidationError as exc:
                db.rollback()
                increment("daily_contest.submit.validation_errors")
                log_exception_event("daily_contest.judgment_validation_failed", exc, contest_id=contest_id, object_id=object_id)
                raise HTTPException(status_code=502, detail=f"日赛评审结果校验失败：{exc.public_reason}") from exc
            except RuntimeError as exc:
                db.rollback()
                increment("daily_contest.submit.errors")
                log_exception_event("daily_contest.judgment_failed", exc, contest_id=contest_id, object_id=object_id)
                raise HTTPException(
                    status_code=502,
                    detail=llm_failure_public_message(exc, "日赛评审暂时失败，请稍后重试"),
                ) from exc

            contest = db.get(DailyContest, contest_id)
            if contest is None:
                raise HTTPException(status_code=404, detail="日赛不存在")
            if contest.leaderboard_version != version_before:
                if attempt == 0:
                    continue
                raise HTTPException(status_code=409, detail="日赛榜单刚刚变化，请重试提交")
            leaderboard = current_leaderboard(db, contest.id)

            judgment = timed.data
            assert isinstance(judgment, LLMDailyContestJudgment)
            id_to_submission = {item.id: item for item in leaderboard}
            current_ids = [item.id for item in leaderboard]
            ordered_ids = _ordered_ranked_ids(judgment, current_ids, candidate_temp_id)
            ranked_ids = _ranked_for_single_best_per_user(ordered_ids, id_to_submission, candidate_temp_id, user_id)
            entered = judgment.eligible and candidate_temp_id in ranked_ids
            candidate_rank = ranked_ids.index(candidate_temp_id) + 1 if entered else None
            now = utcnow()
            submission = DailyContestSubmission(
                contest_id=contest.id,
                user_id=user_id,
                user_nickname=user_nickname,
                object_id=object_id,
                object_snapshot_json=object_snapshot_json,
                eligible=judgment.eligible,
                entered_leaderboard=entered,
                final_rank=candidate_rank,
                judge_comment=judgment.judge_comment,
                comparison_json=json.dumps(judgment.comparison, ensure_ascii=False),
                leaderboard_version=version_before,
                llm_raw_response=timed.raw,
                llm_latency_ms=timed.latency_ms,
                created_at=now,
            )
            db.add(submission)
            db.flush()

            if entered:
                final_ids = [submission.id if item == candidate_temp_id else item for item in ranked_ids]
                for item in leaderboard:
                    item.entered_leaderboard = False
                    item.final_rank = None
                for index, ranked_id in enumerate(final_ids, start=1):
                    ranked_submission = submission if ranked_id == submission.id else id_to_submission[ranked_id]
                    ranked_submission.entered_leaderboard = True
                    ranked_submission.final_rank = index
                contest.leaderboard_version += 1
                contest.updated_at = now
            db.commit()
            db.refresh(submission)
            db.refresh(contest)
            increment("daily_contest.submissions")
            log_event(
                logging.INFO,
                "daily_contest.submitted",
                contest_id=contest.id,
                user_id=user_id,
                object_id=object_id,
                eligible=judgment.eligible,
                entered_leaderboard=entered,
                final_rank=candidate_rank,
            )
            payload = daily_contest_response(db, contest, user_id)
            payload["submission"] = submission_payload(submission)
            return payload
    raise HTTPException(status_code=409, detail="日赛榜单刚刚变化，请重试提交")


async def update_today_contest_theme(
    db: Session,
    *,
    title: str,
    description: str,
    judging_goal: str,
    constraints: list[str],
) -> tuple[DailyContest, int]:
    contest = await ensure_daily_contest(db)
    normalized_title = validate_simplified_chinese_text(title, "title", required=True) or ""
    normalized_description = validate_simplified_chinese_text(description, "description", required=True) or ""
    normalized_goal = validate_simplified_chinese_text(judging_goal, "judging_goal", required=True) or ""
    normalized_constraints = [
        validate_simplified_chinese_text(item, "constraint", required=True) or ""
        for item in constraints
    ]
    if not 2 <= len(normalized_constraints) <= 4:
        raise ValueError("daily contest constraints must contain 2 to 4 items")

    async with _locked_contest(f"submit:{contest.id}"):
        db.refresh(contest)
        cleared = (
            db.query(DailyContestSubmission)
            .filter(DailyContestSubmission.contest_id == contest.id)
            .delete(synchronize_session=False)
        )
        contest.title = normalized_title
        contest.description = normalized_description
        contest.judging_goal = normalized_goal
        contest.constraints_json = json.dumps(normalized_constraints, ensure_ascii=False)
        contest.llm_raw_response = None
        contest.llm_latency_ms = None
        contest.leaderboard_version += 1
        contest.reward_status = "pending"
        contest.reward_payload_json = None
        contest.reward_granted_at = None
        contest.updated_at = utcnow()
        db.commit()
        db.refresh(contest)
        increment("daily_contest.admin_theme_updates")
        log_event(
            logging.INFO,
            "daily_contest.theme_updated_by_admin",
            contest_id=contest.id,
            contest_date=contest.contest_date.isoformat(),
            cleared_submissions=cleared,
        )
        return contest, int(cleared)


def grant_daily_contest_rewards(db: Session, contest: DailyContest) -> None:
    contest.reward_status = contest.reward_status or "pending"
