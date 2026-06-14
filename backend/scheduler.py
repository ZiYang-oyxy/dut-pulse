"""Scheduler — periodic ticks + priority queue + worker pool + daily prune.

Public surface:

    sched = Scheduler(repo, executor)
    await sched.start()
    ...
    await sched.shutdown()

Test-friendly entry points:
    await sched.start_workers(concurrency=N)   # 启动 worker 池(start() 会调用)
    await sched.tick_once()                     # 把 enabled host 入队;返回入队数
    await sched.enqueue_priority(host_id)
    await sched.sample_now(host_id)             # 入优先队列并等待采样落库
    await sched.drain_priority()                # 同步消化优先队列(workers 未启动时使用)
    await sched.wait_idle()                     # 测试辅助:等所有队列+inflight 排空
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from math import ceil
from typing import Any

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from backend.backoff import next_due_ts
from backend.collector import SampleResult, sample_many, sample_one
from backend.repo import Repo
from backend.ssh_runner import SshExecutor

BACKOFF_CAP_SEC = 600  # 失联机退避上限 10min(1800→600:慢机恢复更快)
TICK_SEC = 30  # 固定密拍间隔;每拍只取一批,采样在 sample_interval 周期内均匀铺开

log = logging.getLogger("dut_pulse.scheduler")

PRUNE_HOUR_LOCAL = 4


@dataclass(slots=True)
class TickResult:
    sampled: int
    elapsed_sec: float


@dataclass(slots=True)
class _PriorityJob:
    host_id: int
    future: asyncio.Future[SampleResult | None] | None = None


_QueuedHost = int | _PriorityJob


class Scheduler:
    def __init__(
        self,
        repo: Repo,
        executor: SshExecutor,
        *,
        time_provider: Callable[[], float] = time.time,
    ) -> None:
        self.executor = executor
        self._time = time_provider
        self._repo: Repo = repo
        self._aps: AsyncIOScheduler | None = None
        self._normal_q: asyncio.Queue[int] = asyncio.Queue()
        self._priority_q: asyncio.Queue[_QueuedHost] = asyncio.Queue()
        self._inflight: set[int] = set()
        self._workers: list[asyncio.Task[None]] = []
        self._idle_event: asyncio.Event = asyncio.Event()
        self._idle_event.set()
        self._backoff: dict[int, tuple[int, int]] = {}
        self._tick_lock = asyncio.Lock()
        self._last_prune_ts: int = 0
        self._started = False
        self._repo_inited = False

    @property
    def repo(self) -> Repo:
        return self._repo

    async def _ensure_repo(self) -> None:
        if not self._repo_inited:
            await self._repo.init()
            self._repo_inited = True

    async def start_workers(self, *, concurrency: int) -> None:
        await self._ensure_repo()
        if self._workers:
            return
        for _ in range(concurrency):
            self._workers.append(asyncio.create_task(self._worker()))

    async def start(self) -> None:
        if self._started:
            return
        await self._ensure_repo()
        cfg = await self._repo.get_all_settings()
        interval = int(cfg["sample_interval_sec"])
        await self.start_workers(concurrency=int(cfg.get("ssh_concurrency", 16)))

        self._aps = AsyncIOScheduler()
        # tick 用 TICK_SEC 密拍,每拍只取一批,采样在 sample_interval 周期内自然铺开。
        self._aps.add_job(
            self._tick_job,
            "interval",
            seconds=TICK_SEC,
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
        self._aps.start()
        self._started = True
        log.info(
            "scheduler started: tick every %ss (interval=%ss), prune at %02d:00 (repo=%s)",
            TICK_SEC,
            interval,
            PRUNE_HOUR_LOCAL,
            type(self._repo).__name__,
        )

    async def shutdown(self) -> None:
        if self._aps:
            self._aps.shutdown(wait=False)
            self._aps = None
        for w in self._workers:
            w.cancel()
        for w in self._workers:
            try:
                await w
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
        self._workers.clear()
        close = getattr(self.executor, "close", None)
        if close is not None:
            try:
                await close()
            except Exception:  # noqa: BLE001
                log.exception("executor close error")
        self._started = False
        log.info("scheduler stopped")

    async def tick_once(self) -> TickResult:
        return await self._tick_job()

    async def enqueue_priority(self, host_id: int) -> None:
        self._enqueue_priority(_PriorityJob(host_id))

    async def sample_now(self, host_id: int) -> SampleResult | None:
        """Queue a priority sample and wait until the worker has persisted it."""
        if not self._workers:
            return await self._priority_one(host_id)

        fut: asyncio.Future[SampleResult | None] = asyncio.get_running_loop().create_future()
        self._enqueue_priority(_PriorityJob(host_id, fut))
        return await fut

    def _enqueue_priority(self, item: _PriorityJob) -> None:
        host_id = item.host_id
        if self._workers:
            if host_id not in self._inflight:
                self._inflight.add(host_id)
            self._idle_event.clear()
            self._priority_q.put_nowait(item)
        else:
            self._priority_q.put_nowait(item)

    async def drain_priority(self) -> int:
        """同步消化 priority 队列(workers 未启动时使用)。"""
        count = 0
        while not self._priority_q.empty():
            item = self._priority_q.get_nowait()
            hid = item.host_id if isinstance(item, _PriorityJob) else item
            await self._priority_one(hid)
            count += 1
        return count

    async def wait_idle(self) -> None:
        await self._idle_event.wait()

    async def _next_host(self) -> _QueuedHost:
        while True:
            if not self._priority_q.empty():
                return self._priority_q.get_nowait()
            try:
                return await asyncio.wait_for(self._normal_q.get(), timeout=0.1)
            except TimeoutError:
                if not self._priority_q.empty():
                    continue
                return await self._normal_q.get()

    async def _worker(self) -> None:
        while True:
            hid: int | None = None
            future: asyncio.Future[SampleResult | None] | None = None
            try:
                item = await self._next_host()
                if isinstance(item, _PriorityJob):
                    hid = item.host_id
                    future = item.future
                else:
                    hid = item
                self._idle_event.clear()
                result = await self._priority_one(hid)
                if future is not None and not future.done():
                    future.set_result(result)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                if future is not None and not future.done():
                    future.set_exception(exc)
                log.exception("worker error")
            finally:
                if hid is not None:
                    self._inflight.discard(hid)
                if self._priority_q.empty() and self._normal_q.empty() and not self._inflight:
                    self._idle_event.set()

    async def _tick_job(self) -> TickResult:
        await self._ensure_repo()
        async with self._tick_lock:
            t0 = self._time()
            cfg = await self._repo.get_all_settings()
            hosts = await self._repo.list_hosts(enabled_only=True)
            if not hosts:
                return TickResult(sampled=0, elapsed_sec=0.0)
            if not self._workers:
                # 旧路径(无 worker 池):保持同步语义,便于兼容旧测试。
                await sample_many(hosts, self.executor, self._repo, cfg, now=int(t0))
                return TickResult(sampled=len(hosts), elapsed_sec=self._time() - t0)
            now_ts = int(t0)
            base_interval = int(cfg.get("sample_interval_sec", 60))
            # 收集本拍 eligible host(过滤 inflight + 未到退避到期)。
            eligible: list[int] = []
            for h in hosts:
                if h.id in self._inflight:
                    continue
                fails, last = self._backoff.get(h.id, (0, 0))
                if fails and now_ts < next_due_ts(
                    fails, last_ts=last, base=base_interval, cap=BACKOFF_CAP_SEC
                ):
                    continue
                eligible.append(h.id)
            if not eligible:
                return TickResult(sampled=0, elapsed_sec=self._time() - t0)
            # 算批大小:让所有 eligible 在一个 sample_interval 周期内被铺完。
            ticks_per_interval = max(1, base_interval // TICK_SEC)
            batch = max(1, ceil(len(eligible) / ticks_per_interval))
            # 按 last_seen ts 升序排(最久未采优先);无记录视为 0 → 最高优先。
            latest = await self._repo.get_host_latest_map(eligible)
            eligible.sort(key=lambda hid: latest.get(hid, {}).get("ts", 0))
            picked = eligible[:batch]
            for hid in picked:
                self._inflight.add(hid)
                self._normal_q.put_nowait(hid)
            self._idle_event.clear()
            return TickResult(sampled=len(picked), elapsed_sec=self._time() - t0)

    async def _priority_one(self, host_id: int) -> SampleResult | None:
        await self._ensure_repo()
        host = await self._repo.get_host(host_id)
        if host is None:
            return None
        cfg = await self._repo.get_all_settings()
        result = await sample_one(host, self.executor, self._repo, cfg, now=int(self._time()))
        if result.state in ("UNREACH", "AUTHFAIL"):
            fails, _ = self._backoff.get(host_id, (0, 0))
            self._backoff[host_id] = (fails + 1, int(self._time()))
        else:
            self._backoff.pop(host_id, None)
        return result

    async def _prune_job(self) -> dict[str, Any]:
        await self._ensure_repo()
        cfg = await self._repo.get_all_settings()
        now = int(self._time())
        res = await self._repo.prune_old_data(
            retention_days=cfg["retention_days"],
            raw_excerpt_keep_hours=cfg["raw_excerpt_keep_hours"],
            now=now,
        )
        self._last_prune_ts = now
        log.info("prune: %s", res)
        get = (lambda k: res.get(k, 0)) if isinstance(res, dict) else (lambda k: getattr(res, k, 0))
        return {
            "deleted_samples": get("deleted_samples"),
            "stripped_raw": get("stripped_raw"),
            "deleted_state_changes": get("deleted_state_changes"),
            "deleted_sessions": get("deleted_sessions"),
        }
