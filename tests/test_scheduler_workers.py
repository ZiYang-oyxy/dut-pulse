from pathlib import Path

from backend.db import add_host, init_db
from backend.models import HostIn
from backend.scheduler import Scheduler
from backend.ssh_runner import FakeSshExecutor

GOOD = (
    "===HOST===\nh\n===UPTIME===\n 1 user, load average: 0.0, 0.0, 0.0\n"
    "===NPROC===\n8\n===WHO===\n===W===\n===DF===\n"
    "Filesystem 1024-blocks Used Available Capacity Mounted\n/dev/sda 100 50 50 50% /\n"
    "===MEM===\ntotal used\nMem: 1000 100\n===LAST===\n===PSF===\n===TMUX===\n===END===\n"
)


async def test_tick_enqueues_without_blocking(tmp_path: Path) -> None:
    db = tmp_path / "db.sqlite"
    conn = init_db(db)
    for i in range(20):
        add_host(conn, HostIn(hostname=f"h{i}", ssh_target=f"root@h{i}"))
    responses = {f"root@h{i}": (GOOD, 0) for i in range(20)}
    obs: list[int] = []
    ex = FakeSshExecutor(responses, delay=0.05, concurrency_observer=obs)

    sched = Scheduler(db, ex)
    await sched.start_workers(concurrency=4)
    res = await sched.tick_once()
    assert res.sampled == 20
    await sched.wait_idle()
    rows = conn.execute("SELECT COUNT(*) c FROM samples").fetchone()
    assert rows["c"] == 20
    assert max(obs or [0]) <= 4
    await sched.shutdown()


async def test_sample_now_is_prioritized(tmp_path: Path) -> None:
    db = tmp_path / "db.sqlite"
    conn = init_db(db)
    h = add_host(conn, HostIn(hostname="h", ssh_target="root@h"))
    ex = FakeSshExecutor({"root@h": (GOOD, 0)})
    sched = Scheduler(db, ex)
    await sched.start_workers(concurrency=2)
    await sched.enqueue_priority(h.id)
    await sched.wait_idle()
    rows = conn.execute("SELECT COUNT(*) c FROM samples").fetchone()
    assert rows["c"] == 1
    await sched.shutdown()


async def test_dedup_inflight_no_double_enqueue(tmp_path: Path) -> None:
    """同一 host 在采集中,再次 tick 不应重复入队。"""
    db = tmp_path / "db.sqlite"
    conn = init_db(db)
    add_host(conn, HostIn(hostname="h", ssh_target="root@h"))
    ex = FakeSshExecutor({"root@h": (GOOD, 0)}, delay=0.2)
    sched = Scheduler(db, ex)
    await sched.start_workers(concurrency=1)
    r1 = await sched.tick_once()
    r2 = await sched.tick_once()  # 第二次:host 仍 inflight
    assert r1.sampled == 1
    assert r2.sampled == 0
    await sched.wait_idle()
    await sched.shutdown()
