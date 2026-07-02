from __future__ import annotations

import time

from fastapi import HTTPException


_buckets: dict[tuple[str, int], tuple[float, int]] = {}


def reset_rate_limits() -> None:
    _buckets.clear()


def check_player_rate_limit(user_id: int, bucket: str, limit: int, period_seconds: int = 60) -> None:
    now = time.monotonic()
    key = (bucket, user_id)
    window_start, count = _buckets.get(key, (now, 0))
    if now - window_start >= period_seconds:
        window_start = now
        count = 0
    if count >= limit:
        raise HTTPException(status_code=429, detail="操作过于频繁，请稍后再试")
    _buckets[key] = (window_start, count + 1)

    if len(_buckets) > 10_000:
        expired_before = now - period_seconds
        for item_key, (item_start, _item_count) in list(_buckets.items()):
            if item_start < expired_before:
                _buckets.pop(item_key, None)
