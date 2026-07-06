from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import GameObject, PlayerDiscovery, User
from ..security import hash_password
from .bitmap import set_object
from .easter_eggs import load_easter_egg_objects
from .object_catalog import create_game_object


INITIAL_OBJECTS = [
    {"name": "水", "emoji": "💧", "type": "element", "description": "流动、滋养与变化的基础元素。"},
    {"name": "火", "emoji": "🔥", "type": "element", "description": "燃烧、热量与转化的基础元素。"},
    {"name": "土", "emoji": "🪨", "type": "element", "description": "承载、矿物与生长的基础元素。"},
    {"name": "风", "emoji": "🌬️", "type": "element", "description": "流动、速度与呼吸的基础元素。"},
]


def _unique_admin_nickname(db: Session) -> str:
    requested = (settings.admin_nickname or settings.admin_login).strip() or settings.admin_login
    owner = db.scalar(select(User).where(User.nickname == requested))
    if owner is None or owner.login == settings.admin_login:
        return requested

    base = f"{requested}-{settings.admin_login}"[:35].rstrip("-") or settings.admin_login[:35]
    for suffix in range(1, 1000):
        candidate = f"{base}-{suffix}"
        if len(candidate) > 40:
            candidate = f"{base[: 39 - len(str(suffix))]}-{suffix}"
        if db.scalar(select(User).where(User.nickname == candidate)) is None:
            return candidate
    return f"admin-{settings.admin_login}"[:40]


def bootstrap_database(db: Session) -> None:
    for item in INITIAL_OBJECTS:
        existing = db.scalar(
            select(GameObject).where(GameObject.name == item["name"], GameObject.type == item["type"])
        )
        if not existing:
            create_game_object(db, **item, source="system")
        elif existing.source != "system":
            existing.source = "system"
    db.flush()
    load_easter_egg_objects(db)

    if settings.admin_password:
        admin = db.scalar(select(User).where(User.login == settings.admin_login))
        if admin:
            admin.is_admin = True
            admin.password_hash = hash_password(settings.admin_password)
            grant_initial_objects(db, admin)
        else:
            admin = User(
                login=settings.admin_login,
                nickname=_unique_admin_nickname(db),
                password_hash=hash_password(settings.admin_password),
                is_admin=True,
            )
            db.add(admin)
            db.flush()
            grant_initial_objects(db, admin)


def grant_initial_objects(db: Session, user: User) -> None:
    objects = db.scalars(
        select(GameObject).where(
            GameObject.type == "element",
            GameObject.name.in_([item["name"] for item in INITIAL_OBJECTS]),
        )
    ).all()
    for obj in objects:
        if set_object(db, user.id, obj.id):
            db.add(PlayerDiscovery(user_id=user.id, object_id=obj.id, method="initial"))
