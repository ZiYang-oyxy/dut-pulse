# Phase 1：采集吞吐 —— 连接复用 + 并发解耦 + 批量事务

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers-extended-cc:subagent-driven-development (recommended) or superpowers-extended-cc:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让中控机在 60s tick 内稳定采完 500+ 台目标主机，把单 tick 耗时与 SQLite fsync 次数各砍一个数量级。

**Architecture:** 三处改动互相独立、可分别上线：(1) `AsyncSshExecutor` 引入按 target 复用的持久连接池，消除每次采样的 SSH 握手；(2) `Scheduler` 把"采集"从 tick 钩子里解耦为常驻 worker 池 + 入队，tick 只负责入队全量 host，避免采不完被 APScheduler `coalesce` 静默吞掉；(3) `collector.sample_one` 的多次独立提交合并为单事务，`sample_many` 复用一个写连接做批量提交。

**Tech Stack:** Python 3.11 / asyncio / asyncssh / APScheduler / SQLite(WAL) / pytest + FakeSshExecutor。

---

### Task 1：连接池抽象 —— `SshConnectionPool`

**Goal:** 新增一个按 `(target, jump_target)` 复用 asyncssh 连接的池，提供 `run()` 与 `close_all()`，并能在连接失效时自动重建。

**Files:**
- Create: `backend/ssh_pool.py`
- Test: `tests/test_ssh_pool.py`

**Acceptance Criteria:**
- [ ] 同一 target 连续两次 `run()` 只建立 1 条底层连接（用计数 fake transport 断言）
- [ ] 连接抛 `ConnectionError` 后下次 `run()` 会重建连接而非复用坏连接
- [ ] `close_all()` 关闭所有缓存连接并清空缓存
- [ ] 池对每个 target 持一把 `asyncio.Lock`，并发首次 `run()` 同一 target 只建 1 条连接

**Verify:** `.venv/bin/pytest tests/test_ssh_pool.py -v` → all pass

**Steps:**

- [ ] **Step 1：写失败测试** —— 用注入的 fake connector（不连真机）断言复用与重建。

```python
# tests/test_ssh_pool.py
import asyncio
import pytest
from backend.ssh_pool import SshConnectionPool


class FakeConn:
    def __init__(self, counter, *, broken_on_run=False):
        self.counter = counter
        self.broken_on_run = broken_on_run
        self.closed = False

    async def run(self, command, check=False):
        if self.broken_on_run:
            raise ConnectionError("conn dead")
        class R:
            stdout, stderr, exit_status = "ok", "", 0
        return R()

    def close(self):
        self.closed = True

    async def wait_closed(self):
        return None


def make_connector(counter, *, sequence=None):
    # sequence: 可选的每次返回不同 FakeConn(模拟先坏后好)
    seq = list(sequence or [])

    async def connector(target, jump_target, timeout):
        counter.append(target)
        if seq:
            return seq.pop(0)
        return FakeConn(counter)

    return connector


async def test_reuses_connection_for_same_target():
    counter: list[str] = []
    pool = SshConnectionPool(connector=make_connector(counter))
    await pool.run("root@h1", "echo", timeout=5)
    await pool.run("root@h1", "echo", timeout=5)
    assert counter.count("root@h1") == 1  # 只建一次


async def test_rebuilds_after_connection_error():
    counter: list[str] = []
    bad, good = FakeConn(counter, broken_on_run=True), FakeConn(counter)
    pool = SshConnectionPool(connector=make_connector(counter, sequence=[bad, good]))
    with pytest.raises(ConnectionError):
        await pool.run("root@h1", "echo", timeout=5)
    res = await pool.run("root@h1", "echo", timeout=5)  # 应重建
    assert res.exit_code == 0
    assert counter.count("root@h1") == 2


async def test_concurrent_first_run_builds_once():
    counter: list[str] = []
    pool = SshConnectionPool(connector=make_connector(counter))
    await asyncio.gather(*[pool.run("root@h1", "echo", timeout=5) for _ in range(8)])
    assert counter.count("root@h1") == 1


async def test_close_all_clears_cache():
    counter: list[str] = []
    pool = SshConnectionPool(connector=make_connector(counter))
    await pool.run("root@h1", "echo", timeout=5)
    await pool.close_all()
    await pool.run("root@h1", "echo", timeout=5)
    assert counter.count("root@h1") == 2
```

- [ ] **Step 2：运行测试确认失败**

Run: `.venv/bin/pytest tests/test_ssh_pool.py -v`
Expected: FAIL —— `ModuleNotFoundError: backend.ssh_pool`

- [ ] **Step 3：实现连接池**

```python
# backend/ssh_pool.py
"""按 (target, jump_target) 复用 asyncssh 连接的连接池。

每个 key 一把锁,首次并发只建一条连接;run() 失败即丢弃缓存连接,下次重建。
collector 仍只跑一条聚合命令,池只负责"连接生命周期",不改变命令语义。
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from backend.ssh_runner import SshResult, parse_target

log = logging.getLogger("dut_pulse.ssh_pool")

Connector = Callable[[str, str | None, float], Awaitable[Any]]


async def _default_connector(target: str, jump_target: str | None, timeout: float) -> Any:
    import asyncssh

    user, host, port = parse_target(target)
    kwargs: dict[str, Any] = dict(
        host=host, port=port, username=user, known_hosts=None,
        connect_timeout=timeout, login_timeout=timeout,
    )
    if jump_target is not None:
        ju, jh, jp = parse_target(jump_target)
        jump = await asyncssh.connect(
            host=jh, port=jp, username=ju, known_hosts=None,
            connect_timeout=timeout, login_timeout=timeout,
        )
        kwargs["tunnel"] = jump
    return await asyncssh.connect(**kwargs)


class SshConnectionPool:
    def __init__(self, *, connector: Connector | None = None) -> None:
        self._connector: Connector = connector or _default_connector
        self._conns: dict[tuple[str, str | None], Any] = {}
        self._locks: dict[tuple[str, str | None], asyncio.Lock] = {}

    def _lock(self, key: tuple[str, str | None]) -> asyncio.Lock:
        if key not in self._locks:
            self._locks[key] = asyncio.Lock()
        return self._locks[key]

    async def _get(self, key: tuple[str, str | None], timeout: float) -> Any:
        async with self._lock(key):
            conn = self._conns.get(key)
            if conn is None:
                conn = await self._connector(key[0], key[1], timeout)
                self._conns[key] = conn
            return conn

    async def _drop(self, key: tuple[str, str | None]) -> None:
        conn = self._conns.pop(key, None)
        if conn is not None:
            try:
                conn.close()
                await conn.wait_closed()
            except Exception:  # noqa: BLE001
                pass

    async def run(
        self, target: str, command: str, *, timeout: float, jump_target: str | None = None
    ) -> SshResult:
        key = (target, jump_target)
        conn = await self._get(key, timeout)
        try:
            res = await asyncio.wait_for(conn.run(command, check=False), timeout=timeout)
        except Exception:
            await self._drop(key)  # 坏连接丢弃,下次重建
            raise
        return SshResult(
            stdout=res.stdout or "",
            stderr=res.stderr or "",
            exit_code=int(res.exit_status if res.exit_status is not None else -1),
        )

    async def close_all(self) -> None:
        for key in list(self._conns):
            await self._drop(key)
        self._locks.clear()
```

- [ ] **Step 4：运行测试确认通过**

Run: `.venv/bin/pytest tests/test_ssh_pool.py -v`
Expected: PASS (4 passed)

- [ ] **Step 5：提交**

```bash
git add backend/ssh_pool.py tests/test_ssh_pool.py
git commit -m "feat(ssh): add connection pool reusing asyncssh connections per target"
```

---

### Task 2：`AsyncSshExecutor` 走连接池

**Goal:** 生产 executor 默认通过 `SshConnectionPool` 复用连接，消除每 tick 每台一次握手；保留逐次开连接的旧路径作为可关开关（`pooled=False`）。

**Files:**
- Modify: `backend/ssh_runner.py:113-173`（`AsyncSshExecutor`）
- Modify: `backend/main.py:31`（构造 executor 时启用池）
- Test: `tests/test_ssh_runner_pooled.py`

**Acceptance Criteria:**
- [ ] `AsyncSshExecutor(pooled=True)` 的两次 `run()` 同 target 只触发 1 次底层连接
- [ ] `AsyncSshExecutor()` 默认 `pooled=True`
- [ ] `close()` 协程关闭池；`main._build_app` 在 lifespan 关闭时调用（见 Task 4 接线）
- [ ] 旧 `pooled=False` 路径行为不变（保留 `tests/test_ssh_runner_parse.py` 全绿）

**Verify:** `.venv/bin/pytest tests/test_ssh_runner_pooled.py tests/test_ssh_runner_parse.py -v` → all pass

**Steps:**

- [ ] **Step 1：写失败测试**

```python
# tests/test_ssh_runner_pooled.py
from backend.ssh_runner import AsyncSshExecutor


class FakeConn:
    def __init__(self, counter):
        self.counter = counter
    async def run(self, command, check=False):
        class R:
            stdout, stderr, exit_status = "ok", "", 0
        return R()
    def close(self): ...
    async def wait_closed(self): return None


async def test_executor_pooled_reuses(monkeypatch):
    counter: list[str] = []
    async def fake_connector(target, jump_target, timeout):
        counter.append(target)
        return FakeConn(counter)
    ex = AsyncSshExecutor(pooled=True, connector=fake_connector)
    await ex.run("root@h1", "echo", timeout=5)
    await ex.run("root@h1", "echo", timeout=5)
    assert counter.count("root@h1") == 1
    await ex.close()
```

- [ ] **Step 2：运行测试确认失败**

Run: `.venv/bin/pytest tests/test_ssh_runner_pooled.py -v`
Expected: FAIL —— `AsyncSshExecutor` 不接受 `pooled` / `connector` 参数。

- [ ] **Step 3：改 `AsyncSshExecutor`** —— 新增 `pooled` / `connector`，pooled 时委托池。

```python
# backend/ssh_runner.py —— 替换 AsyncSshExecutor 的 __init__ 与 run
    def __init__(
        self,
        *,
        known_hosts: str | None = None,
        client_keys: list[str] | None = None,
        pooled: bool = True,
        connector=None,  # 仅测试注入;生产用池默认 connector
    ) -> None:
        self.known_hosts = known_hosts
        self.client_keys = client_keys
        self._pool = None
        if pooled:
            from backend.ssh_pool import SshConnectionPool
            self._pool = SshConnectionPool(connector=connector)

    async def close(self) -> None:
        if self._pool is not None:
            await self._pool.close_all()

    async def run(
        self,
        target: str,
        command: str,
        *,
        timeout: float,
        jump_target: str | None = None,
    ) -> SshResult:
        if self._pool is not None:
            return await self._pool.run(
                target, command, timeout=timeout, jump_target=jump_target
            )
        # 旧路径:逐次开连接(保留以便回退)。以下保持原 import asyncssh 实现不变。
        return await self._run_fresh(target, command, timeout=timeout, jump_target=jump_target)
```

把原有逐次开连接的 `run` 主体重命名为 `_run_fresh`（签名与原 `run` 一致，body 原样保留 `backend/ssh_runner.py:145-173` 的逻辑）。

- [ ] **Step 4：运行测试确认通过**

Run: `.venv/bin/pytest tests/test_ssh_runner_pooled.py tests/test_ssh_runner_parse.py -v`
Expected: PASS

- [ ] **Step 5：提交**

```bash
git add backend/ssh_runner.py tests/test_ssh_runner_pooled.py
git commit -m "feat(ssh): AsyncSshExecutor uses connection pool by default (pooled=True)"
```

---

### Task 3：批量事务 —— 单 tick 一次提交

**Goal:** `sample_one` 内部不再多次 `with conn:` 各自提交；改为接受"是否自动提交"开关，`sample_many` 关闭单行提交、在所有 host 写完后一次性提交，把每 tick 数千次 fsync 降到 1 次。

**Files:**
- Modify: `backend/db.py`（`insert_sample` / `record_state_change` / `upsert_session` / `upsert_boot` 增加 `commit: bool = True`）
- Modify: `backend/collector.py:64-230`（`sample_one` 透传 `commit`，`sample_many` 批量提交）
- Test: `tests/test_collector_batch.py`

**Acceptance Criteria:**
- [ ] `sample_many` 处理 N 台后，`conn.total_changes` 反映全部写入且只发生一次提交（用 commit 计数 spy 断言）
- [ ] 单台 `sample_one`（默认 `commit=True`）行为与改动前一致（现有 `tests/test_collector.py` 全绿）
- [ ] 批量路径中任一 host 写失败不影响其余 host 落库（异常隔离仍在 `sample_one` 内兜底）

**Verify:** `.venv/bin/pytest tests/test_collector_batch.py tests/test_collector.py -v` → all pass

**Steps:**

- [ ] **Step 1：写失败测试** —— spy 包住 `conn.commit` 统计调用次数。

```python
# tests/test_collector_batch.py
import sqlite3
from backend.collector import sample_many
from backend.db import add_host, init_db
from backend.models import HostIn
from backend.ssh_runner import FakeSshExecutor
from backend.settings_defaults import DEFAULTS

GOOD = (
    "===HOST===\nh\n===UPTIME===\n 1 user, load average: 0.0, 0.0, 0.0\n"
    "===NPROC===\n8\n===WHO===\n===W===\n===DF===\n"
    "Filesystem 1024-blocks Used Available Capacity Mounted\n/dev/sda 100 50 50 50% /\n"
    "===MEM===\ntotal used\nMem: 1000 100\n===LAST===\n===PSF===\n===TMUX===\n===END===\n"
)


class CommitSpy(sqlite3.Connection):
    pass


async def test_sample_many_commits_once(tmp_path):
    conn = init_db(tmp_path / "db.sqlite")
    h1 = add_host(conn, HostIn(hostname="h1", ssh_target="root@h1"))
    h2 = add_host(conn, HostIn(hostname="h2", ssh_target="root@h2"))
    commits = {"n": 0}
    orig = conn.commit
    def counting_commit():
        commits["n"] += 1
        return orig()
    conn.commit = counting_commit  # type: ignore[assignment]

    ex = FakeSshExecutor({"root@h1": (GOOD, 0), "root@h2": (GOOD, 0)})
    cfg = dict(DEFAULTS)
    res = await sample_many([h1, h2], ex, conn, cfg, now=1000)

    assert len(res) == 2
    assert commits["n"] == 1  # 批量:只提交一次
    rows = conn.execute("SELECT COUNT(*) c FROM samples").fetchone()
    assert rows["c"] == 2
```

- [ ] **Step 2：运行测试确认失败**

Run: `.venv/bin/pytest tests/test_collector_batch.py -v`
Expected: FAIL —— 当前每次 `with conn:` 都提交，`commits["n"] > 1`。

- [ ] **Step 3：给写函数加 `commit` 开关** —— 以 `insert_sample` 为例（其余四个同模式）：

```python
# backend/db.py —— insert_sample 改为可选提交
def insert_sample(conn, host_id, s, *, commit: bool = True) -> int:
    cur = conn.execute(
        """INSERT INTO samples(...同原...) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (...同原...),
    )
    if commit:
        conn.commit()
    return int(cur.lastrowid or 0)
```

对 `record_state_change` / `upsert_session` / `upsert_boot` 做同样改造：去掉 `with conn:`，改成裸 `conn.execute(...)` + `if commit: conn.commit()`。失败回滚交由调用方在批量边界处理。

- [ ] **Step 4：`sample_one` 透传 + `sample_many` 批量提交**

```python
# backend/collector.py —— sample_one 增加 commit 形参,透传给所有写函数
async def sample_one(host, executor, conn, config, *, now=None, commit: bool = True):
    ...
    sample_id = insert_sample(conn, host.id, sample, commit=False)
    if prev is None or prev.state != decision.state:
        record_state_change(conn, host.id, ts, ..., commit=False)
    for s in parsed.sessions:
        upsert_session(conn, host.id, ..., commit=False)
    for b in parsed.boots:
        upsert_boot(conn, host.id, b.boot_ts, commit=False)
    if commit:
        conn.commit()
    return SampleResult(...)

# sample_many —— 各 host 关闭单行提交,最后统一提交一次
async def sample_many(hosts, executor, conn, config, *, now=None):
    sem = asyncio.Semaphore(int(config.get("ssh_concurrency", 16)))
    async def _one(h):
        async with sem:
            return await sample_one(h, executor, conn, config, now=now, commit=False)
    results = list(await asyncio.gather(*[_one(h) for h in hosts]))
    conn.commit()  # 批量边界:一次 fsync
    return results
```

注意 `sample_one` 顶层 `except`（fatal 兜底，`collector.py:196`）里的 `insert_sample` 也要传 `commit=True`（fatal 时它是独立一行，需立刻落库）。

- [ ] **Step 5：运行测试确认通过**

Run: `.venv/bin/pytest tests/test_collector_batch.py tests/test_collector.py tests/test_db_samples.py -v`
Expected: PASS

- [ ] **Step 6：提交**

```bash
git add backend/db.py backend/collector.py tests/test_collector_batch.py
git commit -m "perf(collector): batch one commit per tick instead of per-write fsync"
```

---

### Task 4：调度解耦 —— tick 入队 + 常驻 worker 池

**Goal:** tick 不再"边采边等"，而是把全量 enabled host 入队；常驻一组 worker 从队列取 host 并发采集，使采集吞吐与 tick 周期解耦，采不完不再被 `coalesce` 静默吞掉。Sample Now 走同一队列的优先通道。

**Files:**
- Modify: `backend/scheduler.py`
- Modify: `backend/main.py`（lifespan 关闭时 `await executor.close()`）
- Test: `tests/test_scheduler_workers.py`
- 保留：`tests/test_scheduler.py`（旧 `tick_once` / `enqueue_priority` / `drain_priority` 行为需仍可用，作为兼容层）

**Acceptance Criteria:**
- [ ] tick 把 N 个 enabled host 全部入队后立即返回（不阻塞等待采集完成）
- [ ] worker 池并发上限 = `ssh_concurrency`，可用 `concurrency_observer` 断言峰值不超限
- [ ] Sample Now 入队后被优先于普通 tick 队列处理（优先队列语义保留）
- [ ] 单 tick 内同一 host 不重复入队（去重 set），防止采集慢于 tick 时队列堆积
- [ ] 关闭时 worker 优雅取消，无未捕获异常

**Verify:** `.venv/bin/pytest tests/test_scheduler_workers.py tests/test_scheduler.py -v` → all pass

**Steps:**

- [ ] **Step 1：写失败测试** —— 断言 tick 入队不阻塞、并发受控、优先优先。

```python
# tests/test_scheduler_workers.py
import asyncio
from backend.scheduler import Scheduler
from backend.db import add_host, init_db
from backend.models import HostIn
from backend.ssh_runner import FakeSshExecutor

GOOD = (
    "===HOST===\nh\n===UPTIME===\n 1 user, load average: 0.0, 0.0, 0.0\n"
    "===NPROC===\n8\n===WHO===\n===W===\n===DF===\n"
    "Filesystem 1024-blocks Used Available Capacity Mounted\n/dev/sda 100 50 50 50% /\n"
    "===MEM===\ntotal used\nMem: 1000 100\n===LAST===\n===PSF===\n===TMUX===\n===END===\n"
)


async def test_tick_enqueues_without_blocking(tmp_path):
    conn = init_db(tmp_path / "db.sqlite")
    hosts = [add_host(conn, HostIn(hostname=f"h{i}", ssh_target=f"root@h{i}")) for i in range(20)]
    responses = {f"root@h{i}": (GOOD, 0) for i in range(20)}
    obs: list[int] = []
    ex = FakeSshExecutor(responses, delay=0.05, concurrency_observer=obs)

    sched = Scheduler(tmp_path / "db.sqlite", ex)
    sched._conn = conn  # 复用同一连接,便于断言
    await sched.start_workers(concurrency=4)
    await sched.tick_once()           # 应立即返回(只入队)
    await sched.wait_idle()           # 等队列排空(测试辅助)
    assert conn.execute("SELECT COUNT(*) c FROM samples").fetchone()["c"] == 20
    assert max(obs or [0]) <= 4       # worker 并发不超 4
    await sched.shutdown()


async def test_sample_now_is_prioritized(tmp_path):
    conn = init_db(tmp_path / "db.sqlite")
    h = add_host(conn, HostIn(hostname="h", ssh_target="root@h"))
    ex = FakeSshExecutor({"root@h": (GOOD, 0)})
    sched = Scheduler(tmp_path / "db.sqlite", ex)
    sched._conn = conn
    await sched.start_workers(concurrency=2)
    await sched.enqueue_priority(h.id)
    await sched.wait_idle()
    assert conn.execute("SELECT COUNT(*) c FROM samples").fetchone()["c"] == 1
    await sched.shutdown()
```

- [ ] **Step 2：运行测试确认失败**

Run: `.venv/bin/pytest tests/test_scheduler_workers.py -v`
Expected: FAIL —— `Scheduler` 无 `start_workers` / `wait_idle`，且 tick 仍阻塞等待。

- [ ] **Step 3：改 `Scheduler`** —— 双队列（priority + normal）+ worker 池 + 去重。

```python
# backend/scheduler.py —— 关键改动(在现有类上叠加)
    def __init__(self, db_path, executor, *, time_provider=time.time):
        ...原有字段...
        self._normal_q: asyncio.Queue[int] = asyncio.Queue()
        self._priority_q: asyncio.Queue[int] = asyncio.Queue()
        self._inflight: set[int] = set()         # 去重:已入队/在采的 host
        self._workers: list[asyncio.Task] = []
        self._idle_event: asyncio.Event = asyncio.Event()
        self._idle_event.set()

    async def start_workers(self, *, concurrency: int) -> None:
        if self._conn is None:
            self._conn = init_db(self.db_path)
        for _ in range(concurrency):
            self._workers.append(asyncio.create_task(self._worker()))

    async def _next_host(self) -> int:
        # 优先队列空才取普通队列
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
            try:
                hid = await self._next_host()
                self._idle_event.clear()
                await self._priority_one(hid)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                log.exception("worker error")
            finally:
                self._inflight.discard(hid)
                if self._priority_q.empty() and self._normal_q.empty() and not self._inflight:
                    self._idle_event.set()

    async def _tick_job(self):
        if self._conn is None:
            self._conn = init_db(self.db_path)
        t0 = self._time()
        hosts = list_hosts(self._conn, enabled_only=True)
        n = 0
        for h in hosts:
            if h.id in self._inflight:        # 去重:上轮没采完的不重复入队
                continue
            self._inflight.add(h.id)
            self._normal_q.put_nowait(h.id)
            n += 1
        if n:
            self._idle_event.clear()
        return TickResult(sampled=n, elapsed_sec=self._time() - t0)

    async def enqueue_priority(self, host_id: int) -> None:
        if host_id not in self._inflight:
            self._inflight.add(host_id)
            self._idle_event.clear()
        self._priority_q.put_nowait(host_id)

    async def wait_idle(self) -> None:        # 测试辅助
        await self._idle_event.wait()
```

`start()` 里在 `self._aps.start()` 之前调用 `await self.start_workers(concurrency=int(cfg["ssh_concurrency"]))`；`shutdown()` 里取消 `self._workers` 并 `await executor.close()`（若有 `close`）。
保留旧 `drain_priority()` —— 改为：把 priority 队列逐个交给 `_priority_one`（兼容旧测试用例 `test_scheduler.py`）。`tick_once()` 仍返回 `TickResult`，语义改为"入队数"。

- [ ] **Step 4：main.py 接线关闭池**

```python
# backend/main.py —— create_app 后,确保 lifespan 关闭时关池。
# 由于 executor.close 在 Scheduler.shutdown 内调用,这里只需保证传入 pooled executor:
    executor = AsyncSshExecutor()        # pooled=True 默认
    return create_app(db_path, executor=executor)
```
在 `backend/scheduler.py:shutdown()` 末尾追加：
```python
        close = getattr(self.executor, "close", None)
        if close is not None:
            try:
                await close()
            except Exception:  # noqa: BLE001
                log.exception("executor close error")
```

- [ ] **Step 5：运行测试确认通过**

Run: `.venv/bin/pytest tests/test_scheduler_workers.py tests/test_scheduler.py -v`
Expected: PASS

- [ ] **Step 6：提交**

```bash
git add backend/scheduler.py backend/main.py tests/test_scheduler_workers.py
git commit -m "feat(scheduler): decouple collection into worker pool; tick only enqueues"
```

---

### Task 5：失联主机退避调度

**Goal:** 连续失联的 host 降低采样频率（指数退避），避免一批失联机长期占满 worker、拖慢健康机；恢复可达后立即回到正常频率。

**Files:**
- Modify: `backend/scheduler.py`（入队前查退避表）
- Create: `backend/backoff.py`（纯函数 `next_due_ts(consecutive_fail, last_ts, base_interval, cap)`）
- Test: `tests/test_backoff.py`、`tests/test_scheduler_backoff.py`

**Acceptance Criteria:**
- [ ] `next_due_ts`：失败 0 次 → 下次 = last + base；失败 k 次 → last + min(base·2^k, cap)
- [ ] tick 入队时跳过"未到下次到期时间"的失联 host
- [ ] host 一旦采到 reachable=1，退避计数清零，下个 tick 即入队
- [ ] 退避状态在内存（重启后归零，可接受）

**Verify:** `.venv/bin/pytest tests/test_backoff.py tests/test_scheduler_backoff.py -v` → all pass

**Steps:**

- [ ] **Step 1：写纯函数失败测试**

```python
# tests/test_backoff.py
from backend.backoff import next_due_ts

def test_no_failure_uses_base():
    assert next_due_ts(0, last_ts=100, base=60, cap=1800) == 160

def test_exponential_growth():
    assert next_due_ts(1, last_ts=100, base=60, cap=1800) == 100 + 120
    assert next_due_ts(3, last_ts=100, base=60, cap=1800) == 100 + 480

def test_capped():
    assert next_due_ts(20, last_ts=100, base=60, cap=1800) == 100 + 1800
```

- [ ] **Step 2：运行测试确认失败**

Run: `.venv/bin/pytest tests/test_backoff.py -v`
Expected: FAIL —— `backend.backoff` 不存在。

- [ ] **Step 3：实现纯函数**

```python
# backend/backoff.py
"""失联主机退避:连续失败越多,下次到期越晚,封顶 cap。纯函数,易测。"""
from __future__ import annotations


def next_due_ts(consecutive_fail: int, *, last_ts: int, base: int, cap: int) -> int:
    if consecutive_fail <= 0:
        return last_ts + base
    delay = min(base * (2 ** consecutive_fail), cap)
    return last_ts + delay
```

- [ ] **Step 4：scheduler 接入退避表** —— 在 `Scheduler` 维护 `dict[int, tuple[int, int]]`（host_id → (consecutive_fail, last_ts)）。`_priority_one` 采完后按 `SampleResult.state == "UNREACH"` 更新计数；`_tick_job` 入队前查 `next_due_ts > now` 则跳过。新增 `tests/test_scheduler_backoff.py` 用 `FakeSshExecutor` 让某 host 抛 `ConnectionError`，断言其在退避窗口内不被再次入队、恢复后立即入队。

```python
# backend/scheduler.py 片段
from backend.backoff import next_due_ts
# __init__: self._backoff: dict[int, tuple[int, int]] = {}
# _tick_job 入队判断:
    now = int(self._time())
    for h in hosts:
        fails, last = self._backoff.get(h.id, (0, 0))
        if fails and now < next_due_ts(fails, last_ts=last, base=base_interval, cap=1800):
            continue
        ...入队...
# _priority_one 末尾(拿到 result 后):
    if result.state == "UNREACH":
        fails, _ = self._backoff.get(host_id, (0, 0))
        self._backoff[host_id] = (fails + 1, int(self._time()))
    else:
        self._backoff.pop(host_id, None)
```
（`_priority_one` 需返回 `SampleResult`，当前返回 `None`，改为 `return await sample_one(...)`。）

- [ ] **Step 5：运行测试确认通过**

Run: `.venv/bin/pytest tests/test_backoff.py tests/test_scheduler_backoff.py -v`
Expected: PASS

- [ ] **Step 6：提交**

```bash
git add backend/backoff.py backend/scheduler.py tests/test_backoff.py tests/test_scheduler_backoff.py
git commit -m "feat(scheduler): exponential backoff for unreachable hosts"
```

---

### Task 6：默认并发提升 + 回归冒烟

**Goal:** 把 `ssh_concurrency` 默认值从 16 提升到 64，跑全量后端测试 + 冒烟，确认 Phase 1 整体无回归。

**Files:**
- Modify: `backend/settings_defaults.py:DEFAULTS["ssh_concurrency"]`（16 → 64）
- Verify only: `tests/`、`scripts/smoke_api.sh`

**Acceptance Criteria:**
- [ ] `ssh_concurrency` 默认 64
- [ ] `.venv/bin/pytest` 全绿
- [ ] `bash scripts/smoke_api.sh` 通过

**Verify:** `.venv/bin/pytest && bash scripts/smoke_api.sh` → all pass

**Steps:**

- [ ] **Step 1：改默认值**

```python
# backend/settings_defaults.py
    "ssh_concurrency": 64,  # int, 并发 collector 数(Phase1: 16→64)
```

- [ ] **Step 2：全量回归**

Run: `.venv/bin/pytest -q`
Expected: all pass（注意 `test_db_settings.py` 若硬编码 16 需同步更新断言）

- [ ] **Step 3：冒烟**

Run: `bash scripts/smoke_api.sh`
Expected: 5 endpoint 全通过

- [ ] **Step 4：提交**

```bash
git add backend/settings_defaults.py tests/test_db_settings.py
git commit -m "perf(config): raise default ssh_concurrency 16->64 for 500-host scale"
```

---

## 验收口径（Phase 1 完成判据）

- [ ] 全量后端测试通过：`.venv/bin/pytest`
- [ ] 同 target 重复采样只建 1 条 SSH 连接（Task 1/2 测试断言）
- [ ] 单 tick 只发生 1 次 commit（Task 3 测试断言）
- [ ] tick 入队不阻塞、worker 并发受控、失联机退避（Task 4/5 测试断言）
- [ ] 冒烟通过：`bash scripts/smoke_api.sh`
- [ ] （部署后）观测单 tick 实际耗时 < `sample_interval_sec`（指标化在 Phase 4）
