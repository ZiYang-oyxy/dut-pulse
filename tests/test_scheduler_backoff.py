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


async def test_unreachable_host_backs_off_and_recovers(tmp_path: Path) -> None:
    db = tmp_path / "db.sqlite"
    conn = init_db(db)
    h = add_host(conn, HostIn(hostname="h", ssh_target="root@h"))

    # 先让 host 失联(无 fake response → ConnectionError → state=UNREACH)
    ex = FakeSshExecutor({})

    cur_time = [1000]
    sched = Scheduler(db, ex, time_provider=lambda: cur_time[0])
    await sched.start_workers(concurrency=1)

    # 第 1 次 tick:入队、采集、记录失败
    r1 = await sched.tick_once()
    assert r1.sampled == 1
    await sched.wait_idle()
    assert h.id in sched._backoff
    fails1, _ = sched._backoff[h.id]
    assert fails1 == 1

    # 立刻再 tick(now 没变):退避窗口内,不应入队
    r2 = await sched.tick_once()
    assert r2.sampled == 0

    # 时间走过退避窗口 + 让 host 恢复可达
    cur_time[0] = 1000 + 3600  # 远超 cap
    ex.responses["root@h"] = (GOOD, 0)
    r3 = await sched.tick_once()
    assert r3.sampled == 1
    await sched.wait_idle()

    # 恢复后退避计数清零
    assert h.id not in sched._backoff

    await sched.shutdown()
