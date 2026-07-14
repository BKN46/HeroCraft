from __future__ import annotations

import asyncio
import math
import re
import time
from dataclasses import dataclass


OBJECT_DETAIL_PATH_PATTERN = re.compile(r"^/api/objects/\d+$")


@dataclass(frozen=True)
class LimitDecision:
    allowed: bool
    retry_after_seconds: int = 0
    reason: str | None = None


@dataclass
class _KeyState:
    window_started_at: float
    request_count: int = 0
    in_flight: int = 0
    last_seen_at: float = 0


class RequestLimiter:
    def __init__(
        self,
        *,
        max_concurrent: int,
        requests_per_window: int,
        window_seconds: int,
    ) -> None:
        self.max_concurrent = max(1, max_concurrent)
        self.requests_per_window = max(1, requests_per_window)
        self.window_seconds = max(1, window_seconds)
        self._in_flight = 0
        self._states: dict[str, _KeyState] = {}
        self._lock = asyncio.Lock()

    async def acquire(self, key: str, *, now: float | None = None) -> LimitDecision:
        current_time = time.monotonic() if now is None else now
        async with self._lock:
            self._prune(current_time)
            state = self._states.get(key)
            if state is None:
                state = _KeyState(window_started_at=current_time, last_seen_at=current_time)
                self._states[key] = state
            elif current_time - state.window_started_at >= self.window_seconds:
                state.window_started_at = current_time
                state.request_count = 0

            state.last_seen_at = current_time
            if state.request_count >= self.requests_per_window:
                retry_after = max(
                    1,
                    math.ceil(self.window_seconds - (current_time - state.window_started_at)),
                )
                return LimitDecision(False, retry_after, "rate")
            if self._in_flight >= self.max_concurrent:
                return LimitDecision(False, 1, "capacity")

            state.request_count += 1
            state.in_flight += 1
            self._in_flight += 1
            return LimitDecision(True)

    async def release(self, key: str, *, now: float | None = None) -> None:
        current_time = time.monotonic() if now is None else now
        async with self._lock:
            state = self._states.get(key)
            if state is None or state.in_flight <= 0:
                return
            state.in_flight -= 1
            state.last_seen_at = current_time
            self._in_flight = max(0, self._in_flight - 1)

    def _prune(self, now: float) -> None:
        stale_before = now - (self.window_seconds * 2)
        stale_keys = [
            key
            for key, state in self._states.items()
            if state.in_flight == 0 and state.last_seen_at < stale_before
        ]
        for key in stale_keys:
            del self._states[key]


def is_object_detail_request(method: str, path: str) -> bool:
    return method == "GET" and OBJECT_DETAIL_PATH_PATTERN.fullmatch(path) is not None
