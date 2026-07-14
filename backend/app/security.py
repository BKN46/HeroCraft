from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import settings
from .db import get_db
from .models import User

COOKIE_NAME = "hc_session"


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 200_000)
    return "pbkdf2_sha256$200000$%s$%s" % (
        base64.urlsafe_b64encode(salt).decode("ascii"),
        base64.urlsafe_b64encode(digest).decode("ascii"),
    )


def verify_password(password: str, encoded: str) -> bool:
    try:
        scheme, iterations, salt_b64, digest_b64 = encoded.split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        salt = base64.urlsafe_b64decode(salt_b64.encode("ascii"))
        expected = base64.urlsafe_b64decode(digest_b64.encode("ascii"))
        actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, int(iterations))
        return secrets.compare_digest(actual, expected)
    except Exception:
        return False


def _sign(payload: bytes) -> str:
    return base64.urlsafe_b64encode(
        hmac.new(settings.secret_key.encode("utf-8"), payload, hashlib.sha256).digest()
    ).decode("ascii")


def create_token(user_id: int) -> str:
    payload: dict[str, Any] = {
        "user_id": user_id,
        "exp": int((datetime.now(timezone.utc) + timedelta(seconds=settings.token_ttl_seconds)).timestamp()),
        "nonce": secrets.token_urlsafe(12),
    }
    payload_bytes = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    payload_b64 = base64.urlsafe_b64encode(payload_bytes).decode("ascii")
    return f"{payload_b64}.{_sign(payload_bytes)}"


def decode_token(token: str) -> int | None:
    try:
        payload_b64, signature = token.split(".", 1)
        payload_bytes = base64.urlsafe_b64decode(payload_b64.encode("ascii"))
        if not secrets.compare_digest(_sign(payload_bytes), signature):
            return None
        payload = json.loads(payload_bytes)
        if int(payload["exp"]) < int(datetime.now(timezone.utc).timestamp()):
            return None
        return int(payload["user_id"])
    except Exception:
        return None


def set_auth_cookie(response: Response, user_id: int) -> None:
    response.set_cookie(
        COOKIE_NAME,
        create_token(user_id),
        httponly=True,
        secure=False,
        samesite="lax",
        max_age=settings.token_ttl_seconds,
        path="/",
    )


def clear_auth_cookie(response: Response) -> None:
    response.delete_cookie(COOKIE_NAME, path="/")


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    token = request.cookies.get(COOKIE_NAME)
    auth_header = request.headers.get("authorization")
    if not token and auth_header and auth_header.lower().startswith("bearer "):
        token = auth_header.split(" ", 1)[1].strip()
    user_id = decode_token(token) if token else None
    if not user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="请先登录")
    user = db.scalar(select(User).where(User.id == user_id))
    if not user:
        db.commit()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="登录状态已失效")
    if user.is_banned:
        db.commit()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="账号已被限制")
    # Release the read-only auth transaction before FastAPI schedules the endpoint.
    # expire_on_commit=False keeps this attached User reusable by write endpoints.
    db.commit()
    return user


def require_admin(user: User = Depends(get_current_user)) -> User:
    if not user.is_admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="需要管理员权限")
    return user
