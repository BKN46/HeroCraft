from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass

from ..config import settings
from ..db import session_scope
from .consistency import combined_consistency_report
from .metrics import increment
from .runtime_logging import log_event, log_exception_event
from .scene_leaderboard import refresh_all_scene_leaderboards


def refresh_scene_leaderboards_job() -> None:
    with session_scope() as db:
        refreshed = refresh_all_scene_leaderboards(db)
        increment("tasks.scene_leaderboard_refresh.success")
        log_event(
            logging.INFO,
            "task.scene_leaderboard_refresh",
            scene_ids=[item.scene_id for item in refreshed],
            generated_at=[item.generated_at.isoformat() for item in refreshed],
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
                name="scene_leaderboard_refresh",
                interval_seconds=settings.scene_leaderboard_refresh_interval_seconds,
                callback=refresh_scene_leaderboards_job,
            ),
            ScheduledJob(
                name="consistency_check",
                interval_seconds=settings.consistency_check_interval_seconds,
                callback=consistency_check_job,
            ),
        ]
    )
