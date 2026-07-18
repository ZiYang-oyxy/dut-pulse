"""/api/hosts 的活跃 heatmap 字段聚合 — 单状态桶 vs 多状态桶。

桶内只有一种状态时返回字符串(向后兼容),多状态时返回 {dom, dist} 对象。
dom 按 PRIORITY = ["BUSY","IDLE_R","OCCUPIED","FREE","AUTHFAIL","UNREACH"] 选最忙的。
"""

from __future__ import annotations

import time

import pytest

import backend.app as app_module


def test_dashboard_window_specs():
    assert getattr(app_module, "DASHBOARD_WINDOW_SPECS", None) == {
        "24h": (24, 3600),
        "7d": (28, 21600),
        "30d": (30, 86400),
    }


async def _add_host(repo, ssh_target: str = "root@1.2.3.4") -> int:
    async with repo.pool.acquire() as c:
        row = await c.fetchrow(
            "INSERT INTO hosts(ssh_target, hostname, enabled) VALUES($1,$2,true) RETURNING id",
            ssh_target,
            "h1",
        )
        return row["id"]


async def _add_sample(repo, host_id: int, ts: int, state: str) -> None:
    async with repo.pool.acquire() as c:
        await c.execute(
            """
            INSERT INTO samples(host_id, ts, reachable, state)
            VALUES($1, $2, $3, $4)
            """,
            host_id,
            ts,
            state != "UNREACH",
            state,
        )


async def test_heatmap_single_state_bucket_returns_string(app_client, pg_repo):
    client, _ = app_client
    hid = await _add_host(pg_repo)
    now = int(time.time())
    # 24h 窗口,bucket=1h。在 now-30min 桶内塞两条 BUSY:仍是单状态 → 字符串
    await _add_sample(pg_repo, hid, now - 1800, "BUSY")
    await _add_sample(pg_repo, hid, now - 1500, "BUSY")

    r = await client.get("/api/hosts", params={"window": "24h"})
    assert r.status_code == 200
    hosts = r.json()["hosts"]
    [h] = [x for x in hosts if x["id"] == hid]
    hm = h["heatmap"]
    # 倒序后最近桶在末尾
    assert hm[-1] == "BUSY"


async def test_heatmap_mixed_state_bucket_returns_dist(app_client, pg_repo):
    client, _ = app_client
    hid = await _add_host(pg_repo)
    now = int(time.time())
    # 同一 1h 桶内:3 条 BUSY + 5 条 FREE → dom=BUSY (PRIORITY 最高), dist={BUSY:3, FREE:5}
    base = now - 1800
    for i in range(3):
        await _add_sample(pg_repo, hid, base - i * 60, "BUSY")
    for i in range(5):
        await _add_sample(pg_repo, hid, base - 200 - i * 60, "FREE")

    r = await client.get("/api/hosts", params={"window": "24h"})
    assert r.status_code == 200
    [h] = [x for x in r.json()["hosts"] if x["id"] == hid]
    hm = h["heatmap"]
    bucket = hm[-1]
    assert isinstance(bucket, dict), f"expected dist object, got {bucket!r}"
    assert bucket["dom"] == "BUSY"
    assert bucket["dist"] == {"BUSY": 3, "FREE": 5}


async def test_heatmap_empty_bucket_is_none(app_client, pg_repo):
    client, _ = app_client
    hid = await _add_host(pg_repo)
    r = await client.get("/api/hosts", params={"window": "24h"})
    [h] = [x for x in r.json()["hosts"] if x["id"] == hid]
    hm = h["heatmap"]
    assert all(b == "NONE" for b in hm)


@pytest.mark.parametrize(
    ("window", "expected_count"),
    [("24h", 24), ("7d", 28), ("30d", 30)],
)
async def test_dashboard_window_bucket_counts(app_client, pg_repo, window, expected_count):
    client, _ = app_client
    hid = await _add_host(pg_repo)

    r = await client.get("/api/hosts", params={"window": window})

    assert r.status_code == 200
    [host] = [item for item in r.json()["hosts"] if item["id"] == hid]
    assert len(host["heatmap"]) == expected_count
    assert len(host["login_heatmap"]) == expected_count
    assert len(host["reboot_heatmap"]) == expected_count
