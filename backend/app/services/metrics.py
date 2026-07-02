from __future__ import annotations

import time
from collections import defaultdict
from datetime import datetime, timezone
from threading import Lock

_started_at = datetime.now(timezone.utc)
_started_perf = time.perf_counter()
_counters: defaultdict[str, int] = defaultdict(int)
_timers: dict[str, dict[str, float]] = {}
_lock = Lock()


def increment(name: str, amount: int = 1) -> None:
    with _lock:
        _counters[name] += amount


def observe(name: str, duration_ms: int | float) -> None:
    value = max(0.0, float(duration_ms))
    with _lock:
        timer = _timers.setdefault(name, {"count": 0.0, "total_ms": 0.0, "max_ms": 0.0})
        timer["count"] += 1
        timer["total_ms"] += value
        timer["max_ms"] = max(timer["max_ms"], value)


def snapshot() -> dict:
    with _lock:
        counters = dict(sorted(_counters.items()))
        timers = {
            name: {
                "count": int(values["count"]),
                "total_ms": round(values["total_ms"], 2),
                "avg_ms": round(values["total_ms"] / values["count"], 2) if values["count"] else 0,
                "max_ms": round(values["max_ms"], 2),
            }
            for name, values in sorted(_timers.items())
        }
    return {
        "started_at": _started_at.isoformat(),
        "uptime_seconds": int(time.perf_counter() - _started_perf),
        "counters": counters,
        "timers": timers,
    }
