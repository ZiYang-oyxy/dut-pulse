"""详情页 timeline 三轨重设计 — buckets 字段契约 & 边界。

桶索引方向:0 = 最远(start_ts),count-1 = 最近(now 一侧)。
公式:idx = (ts - start_ts) // bucket_sec
"""

from __future__ import annotations

import time

import pytest


async def _add_host(repo, ssh_target: str = "root@1.2.3.4") -> int:
    async with repo.pool.acquire() as c:
        row = await c.fetchrow(
            "INSERT INTO hosts(ssh_target, hostname, enabled) VALUES($1,$2,true) RETURNING id",
            ssh_target,
            "h1",
        )
        return row["id"]


async def _add_session(repo, host_id: int, user: str, login_ts: int, tty: str = "pts/0") -> None:
    async with repo.pool.acquire() as c:
        await c.execute(
            'INSERT INTO sessions(host_id, "user", from_ip, tty, login_ts) VALUES($1,$2,$3,$4,$5)',
            host_id,
            user,
            "192.0.2.1",
            tty,
            login_ts,
        )


async def _add_boot(repo, host_id: int, boot_ts: int) -> None:
    async with repo.pool.acquire() as c:
        await c.execute(
            "INSERT INTO boots(host_id, boot_ts) VALUES($1,$2)",
            host_id,
            boot_ts,
        )


@pytest.mark.parametrize(
    "window,expect_count,expect_bs",
    [("24h", 24, 3600), ("7d", 168, 3600), ("30d", 30, 86400)],
)
async def test_buckets_shape(app_client, pg_repo, window, expect_count, expect_bs):
    client, _app = app_client
    hid = await _add_host(pg_repo)

    r = await client.get(f"/api/hosts/{hid}", params={"window": window})
    assert r.status_code == 200
    b = r.json()["buckets"]
    assert b["count"] == expect_count
    assert b["bucket_sec"] == expect_bs
    assert len(b["login"]) == expect_count
    assert len(b["reboot"]) == expect_count
    assert len(b["login_detail"]) == expect_count
    assert len(b["login_overflow"]) == expect_count
    # 空数据时全是 0 / 空数组
    assert all(x == 0 for x in b["login"])
    assert all(x == 0 for x in b["reboot"])
    assert all(d == [] for d in b["login_detail"])
    assert all(x == 0 for x in b["login_overflow"])


async def test_buckets_login_overflow_5(app_client, pg_repo):
    client, _app = app_client
    hid = await _add_host(pg_repo)
    now = int(time.time())
    # 24h 窗口,1h/桶。把 7 条登录塞到同一桶(now-2h ~ now-1h 内,大致是桶 idx=21)
    target_ts = now - 90 * 60  # 1.5h ago
    for i in range(7):
        await _add_session(pg_repo, hid, f"u{i}", target_ts - i * 30, tty=f"pts/{i}")

    r = await client.get(f"/api/hosts/{hid}", params={"window": "24h"})
    b = r.json()["buckets"]
    # 找到非零 login 桶
    idxs = [i for i, n in enumerate(b["login"]) if n > 0]
    assert len(idxs) == 1, f"expected 1 non-empty bucket, got {idxs}"
    i = idxs[0]
    assert b["login"][i] == 7
    assert len(b["login_detail"][i]) == 5
    assert b["login_overflow"][i] == 2


async def test_buckets_index_alignment(app_client, pg_repo):
    """桶 i 的 detail 中 login_ts 必须落在 [start_ts + i*bs, start_ts + (i+1)*bs)。"""
    client, _app = app_client
    hid = await _add_host(pg_repo)
    now = int(time.time())
    # 散布在 4 个桶(24h 窗口,1h/桶)
    for i, dt in enumerate([300, 7200, 21600, 43200]):  # 5m / 2h / 6h / 12h ago
        await _add_session(pg_repo, hid, f"u{i}", now - dt, tty=f"pts/{i}")

    r = await client.get(f"/api/hosts/{hid}", params={"window": "24h"})
    b = r.json()["buckets"]
    bs = b["bucket_sec"]
    start = b["start_ts"]
    for i, dets in enumerate(b["login_detail"]):
        for d in dets:
            lo = start + i * bs
            hi = start + (i + 1) * bs
            assert lo <= d["login_ts"] < hi, (
                f"bucket {i}: login_ts {d['login_ts']} not in [{lo}, {hi})"
            )


async def test_buckets_reboot_count(app_client, pg_repo):
    client, _app = app_client
    hid = await _add_host(pg_repo)
    now = int(time.time())
    await _add_boot(pg_repo, hid, now - 3600 * 5)  # 5h ago
    await _add_boot(pg_repo, hid, now - 3600 * 5 + 60)  # 同桶

    r = await client.get(f"/api/hosts/{hid}", params={"window": "24h"})
    b = r.json()["buckets"]
    nonzero = [(i, n) for i, n in enumerate(b["reboot"]) if n > 0]
    assert len(nonzero) == 1
    assert nonzero[0][1] == 2


async def test_buckets_excludes_out_of_window(app_client, pg_repo):
    """超出窗口的 session/boot 不出现在 buckets 中。"""
    client, _app = app_client
    hid = await _add_host(pg_repo)
    now = int(time.time())
    # 24h 窗口外:25 小时之前
    await _add_session(pg_repo, hid, "out", now - 25 * 3600)
    await _add_boot(pg_repo, hid, now - 25 * 3600)
    # 窗口内
    await _add_session(pg_repo, hid, "in", now - 600)

    r = await client.get(f"/api/hosts/{hid}", params={"window": "24h"})
    b = r.json()["buckets"]
    assert sum(b["login"]) == 1
    assert sum(b["reboot"]) == 0


async def test_buckets_start_ts_matches_window(app_client, pg_repo):
    client, _app = app_client
    hid = await _add_host(pg_repo)
    r = await client.get(f"/api/hosts/{hid}", params={"window": "7d"})
    b = r.json()["buckets"]
    # start_ts ≈ now - 168h(允许 5s 漂移,因 server 端 now 与测试 now 略不同)
    expected_diff = 168 * 3600
    diff = int(time.time()) - b["start_ts"]
    assert abs(diff - expected_diff) < 5
