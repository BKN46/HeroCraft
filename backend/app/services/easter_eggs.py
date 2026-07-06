from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import AdminAudit, GameObject
from .language import normalize_object_attrs
from .object_catalog import create_game_object

EASTER_EGG_SOURCE = "easter_egg"
EASTER_EGG_UNOPENED_REASON = "这个彩蛋组合尚未开放，请等待管理员配置配方。"

_OBJECT_FIELDS = {
    "name",
    "emoji",
    "type",
    "description",
    "character_summary",
    "background",
    "specialty",
    "weakness",
}


def _load_json_file(path: Path) -> Any:
    if not path.exists():
        return []
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"彩蛋对象 JSON 格式无效：{exc}") from exc


def _entry_source_key(raw_key: object) -> str:
    if not isinstance(raw_key, str) or not raw_key.strip():
        raise ValueError("彩蛋对象必须提供非空 key")
    key = raw_key.strip()
    if len(key) > 100:
        raise ValueError(f"彩蛋对象 key 过长：{key}")
    return f"{EASTER_EGG_SOURCE}:{key}"


def _entry_attrs(entry: object) -> tuple[str, dict[str, Any]]:
    if not isinstance(entry, dict):
        raise ValueError("彩蛋对象 JSON 每一项都必须是对象")
    source_key = _entry_source_key(entry.get("key") or entry.get("source_key"))
    attrs = {key: entry.get(key) for key in _OBJECT_FIELDS if key in entry}
    attrs = normalize_object_attrs(attrs)
    if not attrs.get("name") or not attrs.get("emoji") or attrs.get("type") not in {
        "element",
        "item",
        "equipment",
        "creature",
        "concept",
    }:
        raise ValueError(f"彩蛋对象 {source_key} 必须提供名称、emoji 和合法类型")
    object_type = attrs.get("type")
    if object_type in {"equipment", "creature"} and not attrs.get("description"):
        raise ValueError(f"彩蛋对象 {source_key} 的装备/生物必须有描述")
    if object_type == "equipment":
        missing = [key for key in ("background", "specialty", "weakness") if not attrs.get(key)]
        if missing:
            raise ValueError(f"彩蛋装备 {source_key} 缺少字段：{', '.join(missing)}")
        attrs["character_summary"] = None
    elif object_type == "creature":
        missing = [
            key
            for key in ("character_summary", "background", "specialty", "weakness")
            if not attrs.get(key)
        ]
        if missing:
            raise ValueError(f"彩蛋生物 {source_key} 缺少字段：{', '.join(missing)}")
    else:
        attrs["character_summary"] = None
        attrs["background"] = None
        attrs["specialty"] = None
        attrs["weakness"] = None
    attrs["source"] = EASTER_EGG_SOURCE
    attrs["source_key"] = source_key
    attrs["first_discoverer_id"] = None
    attrs["first_discoverer_nickname"] = None
    return source_key, attrs


def _changed_fields(obj: GameObject, attrs: dict[str, Any]) -> dict[str, dict[str, Any]]:
    changes: dict[str, dict[str, Any]] = {}
    for key, value in attrs.items():
        if getattr(obj, key) != value:
            changes[key] = {"before": getattr(obj, key), "after": value}
    return changes


def load_easter_egg_objects(db: Session, path: str | Path | None = None) -> dict[str, int]:
    json_path = Path(path or settings.easter_egg_objects_path)
    payload = _load_json_file(json_path)
    if not isinstance(payload, list):
        raise ValueError("彩蛋对象 JSON 顶层必须是数组")

    created = 0
    updated = 0
    unchanged = 0
    seen: set[str] = set()
    for item in payload:
        source_key, attrs = _entry_attrs(item)
        if source_key in seen:
            raise ValueError(f"彩蛋对象 key 重复：{source_key}")
        seen.add(source_key)
        obj = db.scalar(select(GameObject).where(GameObject.source_key == source_key))
        if obj is None:
            obj = db.scalar(select(GameObject).where(GameObject.name == attrs["name"], GameObject.type == attrs["type"]))
        if obj is None:
            create_game_object(db, **attrs)
            created += 1
            db.add(
                AdminAudit(
                    admin_user_id=None,
                    action="load_easter_egg_object",
                    target=source_key,
                    detail_json=json.dumps({"created": attrs}, ensure_ascii=False, sort_keys=True),
                )
            )
            continue
        changes = _changed_fields(obj, attrs)
        if not changes:
            unchanged += 1
            continue
        for key, value in attrs.items():
            setattr(obj, key, value)
        updated += 1
        db.add(
            AdminAudit(
                admin_user_id=None,
                action="load_easter_egg_object",
                target=f"object:{obj.id}",
                detail_json=json.dumps({"source_key": source_key, "changes": changes}, ensure_ascii=False, sort_keys=True),
            )
        )
    db.flush()
    return {"created": created, "updated": updated, "unchanged": unchanged}
