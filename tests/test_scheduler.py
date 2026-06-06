from __future__ import annotations

from pathlib import Path

import pytest

from backend.db import add_host, init_db, latest_sample, list_hosts
from backend.models import HostIn
from backend.scheduler import Scheduler
from backend.ssh_runner import FakeSshExecutor

FIXTURES = Path(__file__).parent / "fixtures"


def _load(name: str) -> str:
    return (FIXTURES / name).read_text()


def _seed_hosts(db: Path, n: int) -> list[str]:
    conn = init_db(db)
    targets: list[str] = []
    for i in range(n):
        t = f"root@{i}.{i}.{i}.{i}"
        add_host(conn, HostIn(hostname=f"h{i}", ssh_target=t))
        targets.append(t)
    conn.close()
    return targets


@pytest.mark.asyncio
async def test_tick_once_samples_all_enabled(tmp_path: Path) -> None:
    db = tmp_path / "db.sqlite"
    targets = _seed_hosts(db, 3)
    fx = FakeSshExecutor({t: (_load("sample_free.txt"), 0) for t in targets})
    sched = Scheduler(db, fx)
    res = await sched.tick_once()
    assert res.sampled == 3
    conn = init_db(db)
    for h in list_hosts(conn):
        s = latest_sample(conn, h.id)
        assert s is not None and s.state == "FREE"


@pytest.mark.asyncio
async def test_priority_queue_processed_immediately(tmp_path: Path) -> None:
    db = tmp_path / "db.sqlite"
    targets = _seed_hosts(db, 1)
    fx = FakeSshExecutor({targets[0]: (_load("sample_busy.txt"), 0)})
    sched = Scheduler(db, fx)
    conn = init_db(db)
    hid = list_hosts(conn)[0].id
    await sched.enqueue_priority(hid)
    n = await sched.drain_priority()
    assert n == 1
    s = latest_sample(conn, hid)
    assert s is not None and s.state == "BUSY"


@pytest.mark.asyncio
async def test_priority_unknown_host_silently_skipped(tmp_path: Path) -> None:
    db = tmp_path / "db.sqlite"
    fx = FakeSshExecutor()
    sched = Scheduler(db, fx)
    await sched.enqueue_priority(9999)
    assert await sched.drain_priority() == 1
    conn = init_db(db)
    assert conn.execute("SELECT COUNT(*) FROM samples").fetchone()[0] == 0


@pytest.mark.asyncio
async def test_start_shutdown_idempotent(tmp_path: Path) -> None:
    db = tmp_path / "db.sqlite"
    _seed_hosts(db, 0)
    fx = FakeSshExecutor()
    sched = Scheduler(db, fx)
    await sched.start()
    await sched.start()
    await sched.shutdown()
    await sched.shutdown()
