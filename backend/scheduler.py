"""Scheduler — periodic ticks + priority queue + daily prune.

Designed to be embedded in a FastAPI lifespan (plan-04). Public surface:

    sched = Scheduler(db_path, executor)
    await sched.start()
    ...
    await sched.shutdown()

For tests we expose the inner steps as awaitables:
    await sched.tick_once()
    await sched.enqueue_priority(host_id)
    await sched.drain_priority()
"""

from __future__ import annotations

import asyncio
import logging
import sqlite3
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from backend.collector import sample_many, sample_one
from backend.db import get_all_settings, get_host, init_db, list_hosts, prune_old_data
from backend.ssh_runner import SshExecutor

log = logging.getLogger("dut_pulse.scheduler")

PRUNE_HOUR_LOCAL = 4


@dataclass(slots=True)
class TickResult:
    sampled: int
    elapsed_sec: float


class Scheduler:
    def __init__(
        self,
        db_path: str | Path,
        executor: SshExecutor,
        *,
        time_provider: Callable[[], float] = time.time,
    ) -> None:
        self.db_path = str(db_path)
        self.executor = executor
        self._time = time_provider
        self._conn: sqlite3.Connection | None = None
        self._aps: AsyncIOScheduler | None = None
        self._priority_q: asyncio.Queue[int] = asyncio.Queue()
        self._tick_lock = asyncio.Lock()
        self._last_prune_ts: int = 0
        self._started = False
        self._priority_task: asyncio.Task[None] | None = None

    async def start(self) -> None:
        if self._started:
            return
        self._conn = init_db(self.db_path)
        cfg = get_all_settings(self._conn)
        interval = int(cfg["sample_interval_sec"])

        self._aps = AsyncIOScheduler()
        self._aps.add_job(
            self._tick_job,
            "interval",
            seconds=interval,
            coalesce=True,
            max_instances=1,
            id="tick",
            next_run_time=datetime.now(),
        )
        self._aps.add_job(
            self._prune_job,
            "cron",
            hour=PRUNE_HOUR_LOCAL,
            minute=0,
            coalesce=True,
            max_instances=1,
            id="prune",
        )
        self._priority_task = asyncio.create_task(self._priority_worker())
        self._aps.start()
        self._started = True
        log.info(
            "scheduler started: tick every %ss, prune at %02d:00",
            interval,
            PRUNE_HOUR_LOCAL,
        )

    async def shutdown(self) -> None:
        if not self._started:
            return
        if self._aps:
            self._aps.shutdown(wait=False)
        if self._priority_task:
            self._priority_task.cancel()
            try:
                await self._priority_task
            except asyncio.CancelledError:
                pass
        if self._conn:
            self._conn.close()
        self._started = False
        log.info("scheduler stopped")

    async def tick_once(self) -> TickResult:
        return await self._tick_job()

    async def enqueue_priority(self, host_id: int) -> None:
        await self._priority_q.put(host_id)

    async def drain_priority(self) -> int:
        count = 0
        while not self._priority_q.empty():
            hid = self._priority_q.get_nowait()
            await self._priority_one(hid)
            count += 1
        return count

    async def _tick_job(self) -> TickResult:
        if self._conn is None:
            self._conn = init_db(self.db_path)
        async with self._tick_lock:
            t0 = self._time()
            cfg = get_all_settings(self._conn)
            hosts = list_hosts(self._conn, enabled_only=True)
            if not hosts:
                return TickResult(sampled=0, elapsed_sec=0.0)
            await sample_many(hosts, self.executor, self._conn, cfg, now=int(t0))
            return TickResult(sampled=len(hosts), elapsed_sec=self._time() - t0)

    async def _priority_one(self, host_id: int) -> None:
        if self._conn is None:
            self._conn = init_db(self.db_path)
        host = get_host(self._conn, host_id)
        if host is None:
            return
        cfg = get_all_settings(self._conn)
        await sample_one(host, self.executor, self._conn, cfg, now=int(self._time()))

    async def _priority_worker(self) -> None:
        while True:
            try:
                hid = await self._priority_q.get()
                await self._priority_one(hid)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                log.exception("priority worker error")

    async def _prune_job(self) -> dict[str, Any]:
        if self._conn is None:
            self._conn = init_db(self.db_path)
        cfg = get_all_settings(self._conn)
        now = int(self._time())
        res = prune_old_data(
            self._conn,
            retention_days=cfg["retention_days"],
            raw_excerpt_keep_hours=cfg["raw_excerpt_keep_hours"],
            now=now,
        )
        self._last_prune_ts = now
        log.info("prune: %s", res)
        return {
            "deleted_samples": res.deleted_samples,
            "stripped_raw": res.stripped_raw,
            "deleted_state_changes": res.deleted_state_changes,
            "deleted_sessions": res.deleted_sessions,
        }
