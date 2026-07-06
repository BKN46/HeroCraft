from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass

from ..config import settings
from ..db import session_scope
from .auto_balance import run_auto_balance_once
from .consistency import combined_consistency_report
from .metrics import increment
from .runtime_logging import log_event, log_exception_event
from .seasons import ensure_current_season, refresh_leaderboard
from .battle import RANKED_BACKGROUNDS


def refresh_leaderboards_job() -> None:
    with session_scope() as db:
        refreshed = [
            refresh_leaderboard(db, mode, background_pool)
            for mode in ("solo", "team")
            for background_pool in RANKED_BACKGROUNDS
        ]
        increment("tasks.leaderboard_refresh.success")
        log_event(
            logging.INFO,
            "task.leaderboard_refresh",
            generated_at=[item.generated_at.isoformat() for item in refreshed],
        )


def season_maintenance_job() -> None:
    with session_scope() as db:
        season = ensure_current_season(db)
        increment("tasks.season_maintenance.success")
        log_event(
            logging.INFO,
            "task.season_maintenance",
            season_month=season.month,
            season_status=season.status,
        )


def consistency_check_job() -> None:
    with session_scope() as db:
        report = combined_consistency_report(db)
        increment("tasks.consistency_check.success" if report.ok else "tasks.consistency_check.failures")
        log_event(
            logging.INFO if report.ok else logging.ERROR,
            "task.consistency_check",
            ok=report.ok,
            error_count=len(report.errors),
            warning_count=len(report.warnings),
            stats=report.stats,
            errors=report.errors[:5],
            warnings=report.warnings[:5],
        )


def auto_balance_job() -> None:
    if not settings.auto_balance_enabled:
        log_event(logging.INFO, "task.auto_balance_skipped", reason="disabled")
        return
    run_auto_balance_once()


@dataclass(frozen=True)
class ScheduledJob:
    name: str
    interval_seconds: int
    callback: Callable[[], None]


class ScheduledTaskManager:
    def __init__(self, jobs: list[ScheduledJob]) -> None:
        self.jobs = jobs
        self._stop_event = asyncio.Event()
        self._tasks: list[asyncio.Task[None]] = []

    def start(self) -> None:
        if self._tasks:
            return
        self._stop_event.clear()
        for job in self.jobs:
            task = asyncio.create_task(self._run_periodic(job), name=f"herocraft:{job.name}")
            self._tasks.append(task)
        increment("tasks.scheduler.started")
        log_event(logging.INFO, "task.scheduler_started", jobs=[job.name for job in self.jobs])

    async def stop(self) -> None:
        if not self._tasks:
            return
        self._stop_event.set()
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()
        increment("tasks.scheduler.stopped")
        log_event(logging.INFO, "task.scheduler_stopped")

    async def _run_periodic(self, job: ScheduledJob) -> None:
        while not self._stop_event.is_set():
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=job.interval_seconds)
                continue
            except TimeoutError:
                pass
            try:
                await asyncio.to_thread(job.callback)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                increment(f"tasks.{job.name}.errors")
                log_exception_event(
                    "task.failed",
                    exc,
                    task=job.name,
                )


def create_task_manager() -> ScheduledTaskManager:
    return ScheduledTaskManager(
        [
            ScheduledJob(
                name="leaderboard_refresh",
                interval_seconds=settings.leaderboard_refresh_interval_seconds,
                callback=refresh_leaderboards_job,
            ),
            ScheduledJob(
                name="season_maintenance",
                interval_seconds=settings.season_maintenance_interval_seconds,
                callback=season_maintenance_job,
            ),
            ScheduledJob(
                name="consistency_check",
                interval_seconds=settings.consistency_check_interval_seconds,
                callback=consistency_check_job,
            ),
            ScheduledJob(
                name="auto_balance",
                interval_seconds=settings.auto_balance_interval_seconds,
                callback=auto_balance_job,
            ),
        ]
    )
