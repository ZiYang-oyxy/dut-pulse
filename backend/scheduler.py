"""Scheduler — periodic ticks + priority queue + worker pool + daily prune.

Public surface:

    sched = Scheduler(db_path_or_repo, executor)
    await sched.start()
    ...
    await sched.shutdown()

The first positional argument can be:
  * a path / DSN string / Path-like → internally wrapped in SqliteRepo
  * an already-constructed Repo (SqliteRepo / PgRepo) → used as-is

Test-friendly entry points:
    await sched.start_workers(concurrency=N)   # 启动 worker 池(start() 会调用)
    await sched.tick_once()                     # 把 enabled host 入队;返回入队数
    await sched.enqueue_priority(host_id)
    await sched.drain_priority()                # 兼容旧测试:同步消化优先队列
    await sched.wait_idle()                     # 测试辅助:等所有队列+inflight 排空
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from backend.api.heatmap import WINDOW_SPECS, rollup_heatmap
from backend.backoff import next_due_ts
from backend.collector import sample_many, sample_one
from backend.repo import Repo
from backend.repo.sqlite_repo import SqliteRepo
from backend.ssh_runner import SshExecutor

BACKOFF_CAP_SEC = 1800

log = logging.getLogger("dut_pulse.scheduler")

PRUNE_HOUR_LOCAL = 4


@dataclass(slots=True)
class TickResult:
    sampled: int
    elapsed_sec: float


def _is_repo(x: Any) -> bool:
    """Quack-test for Repo: must have async list_hosts + get_all_settings."""
    return hasattr(x, "list_hosts") and hasattr(x, "get_all_settings")


class Scheduler:
    def __init__(
        self,
        db_path_or_repo: str | Path | Repo,
        executor: SshExecutor,
        *,
        time_provider: Callable[[], float] = time.time,
    ) -> None:
        self.executor = executor
        self._time = time_provider
        if _is_repo(db_path_or_repo):
            self._repo: Repo = db_path_or_repo  # type: ignore[assignment]
            self._owns_repo = False  # caller manages init/close
            # 与原 SQLite 路径对齐:rollup 走 sqlite raw conn
            self._db_path: str | None = None
        else:
            # path-like → wrap in SqliteRepo (DSN form sqlite:///<abs>)
            p = str(db_path_or_repo)
            if not p.startswith("sqlite:///"):
                # 历史 API:可能是裸路径,转成 DSN
                p_abs = Path(p).expanduser().resolve()
                p = f"sqlite:///{p_abs}"
            self._repo = SqliteRepo(p)
            self._owns_repo = True
            self._db_path = str(db_path_or_repo)
        self._aps: AsyncIOScheduler | None = None
        self._normal_q: asyncio.Queue[int] = asyncio.Queue()
        self._priority_q: asyncio.Queue[int] = asyncio.Queue()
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

    # backwards-compat: a few old tests / paths expected `sched._conn` (a
    # sqlite connection). Give them the underlying SqliteRepo conn when we
    # own a SqliteRepo; for PG it stays None.
    @property
    def _conn(self):  # type: ignore[no-untyped-def]
        if isinstance(self._repo, SqliteRepo) and self._repo._conn is not None:  # noqa: SLF001
            return self._repo._conn  # noqa: SLF001
        return None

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
        # rollup_job 仅 SQLite 后端启用 (rollup_heatmap 需 sqlite conn)。
        # PG 后端目前在 read 路径直接 raw 查询,不需要预聚合。
        if isinstance(self._repo, SqliteRepo):
            self._aps.add_job(
                self._rollup_job,
                "interval",
                minutes=10,
                coalesce=True,
                max_instances=1,
                id="rollup",
            )
        self._aps.start()
        self._started = True
        log.info(
            "scheduler started: tick every %ss, prune at %02d:00 (repo=%s)",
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
        if self._owns_repo and self._repo_inited:
            await self._repo.close()
            self._repo_inited = False
        self._started = False
        log.info("scheduler stopped")

    async def tick_once(self) -> TickResult:
        return await self._tick_job()

    async def enqueue_priority(self, host_id: int) -> None:
        if self._workers:
            if host_id not in self._inflight:
                self._inflight.add(host_id)
            self._idle_event.clear()
            self._priority_q.put_nowait(host_id)
        else:
            self._priority_q.put_nowait(host_id)

    async def drain_priority(self) -> int:
        """兼容旧调用方:同步消化 priority 队列(workers 未启动时使用)。"""
        count = 0
        while not self._priority_q.empty():
            hid = self._priority_q.get_nowait()
            await self._priority_one(hid)
            count += 1
        return count

    async def wait_idle(self) -> None:
        await self._idle_event.wait()

    async def _next_host(self) -> int:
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
            try:
                hid = await self._next_host()
                self._idle_event.clear()
                await self._priority_one(hid)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                log.exception("worker error")
            finally:
                if hid is not None:
                    self._inflight.discard(hid)
                if (
                    self._priority_q.empty()
                    and self._normal_q.empty()
                    and not self._inflight
                ):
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
            n = 0
            for h in hosts:
                if h.id in self._inflight:
                    continue
                fails, last = self._backoff.get(h.id, (0, 0))
                if fails and now_ts < next_due_ts(
                    fails, last_ts=last, base=base_interval, cap=BACKOFF_CAP_SEC
                ):
                    continue
                self._inflight.add(h.id)
                self._normal_q.put_nowait(h.id)
                n += 1
            if n:
                self._idle_event.clear()
            return TickResult(sampled=n, elapsed_sec=self._time() - t0)

    async def _priority_one(self, host_id: int) -> None:
        await self._ensure_repo()
        host = await self._repo.get_host(host_id)
        if host is None:
            return
        cfg = await self._repo.get_all_settings()
        result = await sample_one(
            host, self.executor, self._repo, cfg, now=int(self._time())
        )
        if result.state == "UNREACH":
            fails, _ = self._backoff.get(host_id, (0, 0))
            self._backoff[host_id] = (fails + 1, int(self._time()))
        else:
            self._backoff.pop(host_id, None)

    async def _rollup_job(self) -> dict[str, int]:
        """Materialize completed heatmap buckets across every supported window.
        Idempotent — already-rolled buckets are skipped via INSERT OR IGNORE.
        SQLite-only path; PG instances skip rollup_job at start().
        """
        await self._ensure_repo()
        if not isinstance(self._repo, SqliteRepo):
            return {}
        now = int(self._time())
        out: dict[str, int] = {}
        conn = self._repo._conn  # noqa: SLF001
        for w in WINDOW_SPECS:
            try:
                inserted = rollup_heatmap(conn, window=w, now=now)  # type: ignore[arg-type]
                out[w] = inserted
            except Exception:  # noqa: BLE001
                log.exception("rollup_heatmap failed for window=%s", w)
                out[w] = 0
        log.info("rollup: %s", out)
        return out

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
        # 既支持 sqlite 的 PruneResult dataclass,也支持 pg 返回的 dict。
        get = (
            (lambda k: getattr(res, k, 0))
            if hasattr(res, "deleted_samples")
            else (lambda k: res.get(k, 0))
        )
        return {
            "deleted_samples": get("deleted_samples"),
            "stripped_raw": get("stripped_raw"),
            "deleted_state_changes": get("deleted_state_changes"),
            "deleted_sessions": get("deleted_sessions"),
        }
