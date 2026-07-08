from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Battle, Season, SeasonStanding, User
from ..schemas import (
    BattleOut,
    BattleStartRequest,
    FriendChallengeRequest,
    LeaderboardEntry,
    LeaderboardResponse,
    SeasonOut,
    SeasonStandingOut,
)
from ..security import get_current_user, require_admin
from ..services.battle import RANKED_BACKGROUNDS, are_friends, run_battle_transaction
from ..services.seasons import cached_leaderboard_entries, current_player_entry, ensure_current_season, get_leaderboard_cache, refresh_leaderboard

router = APIRouter(tags=["battles"])

TROPHY_REASONS = {
    "not_applicable": None,
    "granted": None,
    "no_candidate": "对手没有你未拥有的对象，未获得战利品",
}


def validate_leaderboard_scope(mode: str, background: str) -> str:
    if mode not in {"solo", "team"}:
        raise HTTPException(status_code=400, detail="榜单模式错误")
    if background == "神话":
        raise HTTPException(status_code=400, detail="神话池不参与ELO排行")
    if background not in RANKED_BACKGROUNDS:
        raise HTTPException(status_code=400, detail="榜单背景错误")
    return background


def battle_trophy_payload(battle: Battle) -> dict:
    status = battle.trophy_status or "not_applicable"
    if status not in TROPHY_REASONS:
        status = "not_applicable"
    obj = None
    if battle.trophy_snapshot:
        try:
            obj = json.loads(battle.trophy_snapshot)
        except json.JSONDecodeError:
            obj = None
    return {
        "status": status,
        "object": obj,
        "reason": TROPHY_REASONS.get(status),
    }


def battle_participant_nicknames(db: Session, battles: list[Battle]) -> dict[int, str]:
    user_ids = {item.attacker_id for item in battles} | {item.defender_id for item in battles}
    if not user_ids:
        return {}
    rows = db.execute(select(User.id, User.nickname).where(User.id.in_(user_ids))).all()
    return {int(user_id): nickname for user_id, nickname in rows}


def battle_out(db: Session, battle: Battle, participant_nicknames: dict[int, str] | None = None) -> BattleOut:
    if participant_nicknames is None:
        participant_nicknames = battle_participant_nicknames(db, [battle])
    return BattleOut(
        id=battle.id,
        mode=battle.mode,  # type: ignore[arg-type]
        battle_type=battle.battle_type,  # type: ignore[arg-type]
        background_pool=battle.background_pool,  # type: ignore[arg-type]
        attacker_id=battle.attacker_id,
        attacker_nickname=participant_nicknames.get(battle.attacker_id, f"玩家#{battle.attacker_id}"),
        defender_id=battle.defender_id,
        defender_nickname=participant_nicknames.get(battle.defender_id, f"玩家#{battle.defender_id}"),
        winner_user_id=battle.winner_user_id,
        environment=battle.environment,
        weather=battle.weather,
        summary=battle.summary,
        attacker_elo_before=battle.attacker_elo_before,
        attacker_elo_after=battle.attacker_elo_after,
        defender_elo_before=battle.defender_elo_before,
        defender_elo_after=battle.defender_elo_after,
        llm_raw_response=battle.llm_raw_response,
        llm_latency_ms=battle.llm_latency_ms,
        payment_method=getattr(battle, "payment_method", "chance") or "chance",
        diamond_cost=int(getattr(battle, "diamond_cost", 0) or 0),
        llm_total_tokens=int(getattr(battle, "llm_total_tokens", 0) or 0),
        attacker_snapshot=json.loads(battle.attacker_snapshot),
        defender_snapshot=json.loads(battle.defender_snapshot),
        trophy=battle_trophy_payload(battle),
        created_at=battle.created_at,
    )


@router.post("/battles/match", response_model=BattleOut)
async def start_match(
    payload: BattleStartRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BattleOut:
    battle = await run_battle_transaction(db, user, payload.mode, payload.battle_type)
    return battle_out(db, battle)


@router.post("/battles/friend", response_model=BattleOut)
async def friend_challenge(
    payload: FriendChallengeRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BattleOut:
    friend = db.get(User, payload.friend_id)
    if not friend or not are_friends(db, user.id, friend.id):
        raise HTTPException(status_code=404, detail="好友不存在")
    battle = await run_battle_transaction(
        db,
        user,
        payload.mode,
        "friend",
        defender=friend,
        payment_method=payload.payment_method,
    )
    return battle_out(db, battle)


@router.get("/battles/mine", response_model=list[BattleOut])
def my_battles(
    limit: int = Query(default=50, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[BattleOut]:
    battles = db.scalars(
        select(Battle)
        .where(or_(Battle.attacker_id == user.id, Battle.defender_id == user.id))
        .order_by(Battle.id.desc())
        .limit(limit)
    ).all()
    participant_nicknames = battle_participant_nicknames(db, list(battles))
    return [battle_out(db, item, participant_nicknames) for item in battles]


@router.get("/battles/{battle_id}", response_model=BattleOut)
def battle_detail(
    battle_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BattleOut:
    battle = db.get(Battle, battle_id)
    if not battle or (battle.attacker_id != user.id and battle.defender_id != user.id):
        raise HTTPException(status_code=404, detail="战斗不存在")
    return battle_out(db, battle)


@router.get("/leaderboard/{mode}", response_model=list[LeaderboardEntry])
def leaderboard(
    mode: str,
    background: str = Query(default="现实"),
    db: Session = Depends(get_db),
) -> list[LeaderboardEntry]:
    background_pool = validate_leaderboard_scope(mode, background)
    _, cache = get_leaderboard_cache(db, mode, background_pool)
    db.commit()
    return [LeaderboardEntry(**entry) for entry in cached_leaderboard_entries(cache)]


@router.get("/leaderboard/{mode}/snapshot", response_model=LeaderboardResponse)
def leaderboard_snapshot(
    mode: str,
    background: str = Query(default="现实"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> LeaderboardResponse:
    background_pool = validate_leaderboard_scope(mode, background)
    season, cache = get_leaderboard_cache(db, mode, background_pool)
    cached_entries = cached_leaderboard_entries(cache)
    entries = [LeaderboardEntry(**entry) for entry in cached_entries]
    current = current_player_entry(cached_entries, user)
    db.commit()
    return LeaderboardResponse(
        mode=mode,  # type: ignore[arg-type]
        background=background_pool,  # type: ignore[arg-type]
        season_month=season.month,
        generated_at=cache.generated_at,
        entries=entries,
        current_player=LeaderboardEntry(**current) if current else None,
    )


@router.post("/admin/leaderboard/{mode}/refresh", response_model=LeaderboardResponse)
def admin_refresh_leaderboard(
    mode: str,
    background: str = Query(default="现实"),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> LeaderboardResponse:
    background_pool = validate_leaderboard_scope(mode, background)
    cache = refresh_leaderboard(db, mode, background_pool)
    season = db.get(Season, cache.season_id)
    db.commit()
    return LeaderboardResponse(
        mode=mode,  # type: ignore[arg-type]
        background=background_pool,  # type: ignore[arg-type]
        season_month=season.month if season else "",
        generated_at=cache.generated_at,
        entries=[LeaderboardEntry(**entry) for entry in json.loads(cache.entries_json)],
    )


@router.get("/seasons/current", response_model=SeasonOut)
def current_season(db: Session = Depends(get_db)) -> SeasonOut:
    season = ensure_current_season(db)
    db.commit()
    return SeasonOut(
        id=season.id,
        month=season.month,
        starts_at=season.starts_at,
        ends_at=season.ends_at,
        status=season.status,
        archived_at=season.archived_at,
    )


@router.get("/seasons/standings", response_model=list[SeasonStandingOut])
def season_standings(
    month: str,
    mode: str,
    background: str = Query(default="现实"),
    db: Session = Depends(get_db),
) -> list[SeasonStandingOut]:
    background_pool = validate_leaderboard_scope(mode, background)
    rows = db.execute(
        select(SeasonStanding, Season, User)
        .join(Season, Season.id == SeasonStanding.season_id)
        .join(User, User.id == SeasonStanding.user_id)
        .where(
            Season.month == month,
            SeasonStanding.mode == mode,
            SeasonStanding.background_pool == background_pool,
        )
        .order_by(SeasonStanding.rank.asc())
        .limit(100)
    ).all()
    return [
        SeasonStandingOut(
            season_month=season.month,
            mode=standing.mode,  # type: ignore[arg-type]
            background=standing.background_pool,  # type: ignore[arg-type]
            rank=standing.rank,
            user_id=user.id,
            nickname=user.nickname,
            final_elo=standing.final_elo,
            archived_at=standing.archived_at,
        )
        for standing, season, user in rows
    ]
