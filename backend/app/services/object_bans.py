from __future__ import annotations

from fastapi import HTTPException

from ..models import GameObject


def ensure_object_not_banned(obj: GameObject, action: str = "使用") -> None:
    if not obj.is_banned:
        return
    if obj.ban_reason:
        raise HTTPException(status_code=400, detail=f"对象已被封禁，无法{action}：{obj.ban_reason}")
    raise HTTPException(status_code=400, detail=f"对象已被封禁，无法{action}")
