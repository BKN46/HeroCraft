from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import GameObject
from .bitmap import MAX_OBJECT_ID
from .language import normalize_object_attrs


class ObjectCatalogFull(RuntimeError):
    pass


def current_max_object_id(db: Session) -> int:
    return db.scalar(select(func.max(GameObject.id))) or 0


def ensure_object_capacity(db: Session) -> None:
    if current_max_object_id(db) >= MAX_OBJECT_ID:
        raise ObjectCatalogFull(f"object catalog reached supported limit {MAX_OBJECT_ID}")


def create_game_object(db: Session, **attrs) -> GameObject:
    attrs = normalize_object_attrs(attrs)
    explicit_id = attrs.get("id")
    if explicit_id is not None and not 1 <= int(explicit_id) <= MAX_OBJECT_ID:
        raise ValueError(f"object id must be between 1 and {MAX_OBJECT_ID}")
    if explicit_id is None:
        ensure_object_capacity(db)
    obj = GameObject(**attrs)
    db.add(obj)
    db.flush()
    if obj.id <= 0 or obj.id > MAX_OBJECT_ID:
        raise ObjectCatalogFull(f"created object id {obj.id} exceeds supported limit {MAX_OBJECT_ID}")
    return obj
