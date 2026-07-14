from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import User, utcnow
from ..schemas import AuthRequest, AuthResponse, ChangePasswordRequest, ProfileUpdateRequest, RegisterRequest, UserPublic
from ..security import clear_auth_cookie, get_current_user, hash_password, set_auth_cookie, verify_password
from ..services.bootstrap import grant_initial_objects
from ..services.battle import reset_daily_counters
from ..services.economy import STAMINA_MAX, STAMINA_RESERVE_MAX, settle_stamina, stamina_next_recovery_at, stamina_reserve_next_recovery_at
from ..services.client_ip import client_ip_from_request
from ..services.nickname_review import sync_public_nickname_snapshots, validate_player_nickname
from ..services.player_objects import object_storage_limit, player_object_count, reset_player_objects
from .objects import SYNC_DAILY_LIMIT

router = APIRouter(prefix="/auth", tags=["auth"])


def user_public(db: Session, user: User) -> UserPublic:
    reset_daily_counters(user)
    settle_stamina(user)
    return UserPublic(
        id=user.id,
        login=user.login,
        nickname=user.nickname,
        is_admin=user.is_admin,
        is_banned=user.is_banned,
        battle_chances=user.battle_chances,
        sync_count_today=user.sync_count,
        sync_remaining_today=max(0, SYNC_DAILY_LIMIT - user.sync_count),
        stamina=user.stamina,
        stamina_max=STAMINA_MAX,
        stamina_next_recovery_at=stamina_next_recovery_at(user),
        stamina_reserve=user.stamina_reserve,
        stamina_reserve_max=STAMINA_RESERVE_MAX,
        stamina_reserve_next_recovery_at=stamina_reserve_next_recovery_at(user),
        diamonds=user.diamonds,
        wish_points=int(getattr(user, "wish_points", 0) or 0),
        object_storage_count=player_object_count(db, user.id),
        object_storage_limit=object_storage_limit(user),
        craft_category_inheritance_enabled=bool(getattr(user, "craft_category_inheritance_enabled", True)),
        created_at=user.created_at,
        last_login_at=user.last_login_at,
    )


@router.post("/register", response_model=AuthResponse)
def register(
    payload: RegisterRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> AuthResponse:
    if payload.login.strip() != payload.login or " " in payload.login:
        raise HTTPException(status_code=400, detail="登录名不能包含空格")
    if len(payload.password) < 8:
        raise HTTPException(status_code=400, detail="密码至少 8 位")
    try:
        nickname = validate_player_nickname(payload.nickname)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    now = utcnow()
    user = User(
        login=payload.login.lower(),
        nickname=nickname,
        password_hash=hash_password(payload.password),
        battle_chances_date=date.today(),
        stamina=STAMINA_MAX,
        stamina_reserve=0,
        stamina_updated_at=now,
        diamonds=0,
        wish_points=0,
        sync_count_date=date.today(),
        last_login_at=now,
        last_login_ip=client_ip_from_request(request),
    )
    db.add(user)
    try:
        db.flush()
        grant_initial_objects(db, user)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="登录名或昵称已存在") from exc
    set_auth_cookie(response, user.id)
    return AuthResponse(user=user_public(db, user))


@router.post("/login", response_model=AuthResponse)
def login(
    payload: AuthRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> AuthResponse:
    user = db.scalar(select(User).where(User.login == payload.login.lower()))
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="登录名或密码错误")
    if user.is_banned:
        clear_auth_cookie(response)
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="账号已被限制")
    user.last_login_at = utcnow()
    login_ip = client_ip_from_request(request)
    if login_ip is not None:
        user.last_login_ip = login_ip
    set_auth_cookie(response, user.id)
    db.commit()
    return AuthResponse(user=user_public(db, user))


@router.post("/logout")
def logout(response: Response) -> dict[str, bool]:
    clear_auth_cookie(response)
    return {"ok": True}


@router.get("/me", response_model=AuthResponse)
def me(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> AuthResponse:
    reset_daily_counters(user)
    db.commit()
    return AuthResponse(user=user_public(db, user))


@router.patch("/profile", response_model=AuthResponse)
def update_profile(
    payload: ProfileUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AuthResponse:
    nickname = None
    if payload.nickname is not None:
        try:
            nickname = validate_player_nickname(payload.nickname)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    try:
        if nickname is not None and nickname != user.nickname:
            user.nickname = nickname
            sync_public_nickname_snapshots(db, user_id=user.id, nickname=nickname)
        if payload.craft_category_inheritance_enabled is not None:
            user.craft_category_inheritance_enabled = payload.craft_category_inheritance_enabled
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="昵称已存在") from exc
    return AuthResponse(user=user_public(db, user))


@router.patch("/password")
def change_password(
    payload: ChangePasswordRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, bool]:
    if not verify_password(payload.old_password, user.password_hash):
        raise HTTPException(status_code=400, detail="旧密码错误")
    user.password_hash = hash_password(payload.new_password)
    db.commit()
    return {"ok": True}


@router.post("/reset-objects", response_model=AuthResponse)
def reset_objects(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> AuthResponse:
    reset_player_objects(db, user)
    db.commit()
    return AuthResponse(user=user_public(db, user))
