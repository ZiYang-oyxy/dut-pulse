"""/api/insights/* 端到端测试 —— 需要 PG (testcontainers 自动拉)。"""

from __future__ import annotations

import time


async def _add_host(
    repo,
    *,
    ssh_target: str,
    hostname: str,
    category: str | None = None,
    group: str | None = None,
    tags: list[str] | None = None,
) -> int:
    import json as _json

    async with repo.pool.acquire() as c:
        row = await c.fetchrow(
            "INSERT INTO hosts(ssh_target, hostname, category, group_name, tags, "
            "enabled, created_at, updated_at) "
            "VALUES($1,$2,$3,$4,$5::jsonb,true,$6,$6) RETURNING id",
            ssh_target,
            hostname,
            category,
            group,
            _json.dumps(tags or []),
            int(time.time()),
        )
        return row["id"]


async def _insert_samples(repo, host_id: int, states: list[tuple[int, str]]) -> None:
    """states = [(ts, state), ...]。批量塞 samples。"""
    async with repo.pool.acquire() as c:
        for ts, st in states:
            await c.execute(
                "INSERT INTO samples(host_id, ts, reachable, state) VALUES($1,$2,$3,$4)",
                host_id,
                ts,
                st not in ("UNREACH", "AUTHFAIL"),
                st,
            )


async def _insert_sessions(repo, host_id: int, sessions: list[dict]) -> None:
    async with repo.pool.acquire() as c:
        for s in sessions:
            await c.execute(
                'INSERT INTO sessions(host_id, "user", from_ip, tty, login_ts, logout_ts) '
                "VALUES($1,$2,$3,$4,$5,$6)",
                host_id,
                s["user"],
                s.get("from_ip"),
                s.get("tty", "pts/0"),
                s["login_ts"],
                s.get("logout_ts"),
            )


async def _insert_boots(repo, host_id: int, boots: list[int]) -> None:
    async with repo.pool.acquire() as c:
        for ts in boots:
            await c.execute(
                "INSERT INTO boots(host_id, boot_ts) VALUES($1,$2)", host_id, ts
            )


async def test_utilization_basic_ratios(app_client, pg_repo):
    client, _ = app_client
    now = int(time.time())
    h1 = await _add_host(pg_repo, ssh_target="root@1.1.1.1", hostname="bashful")
    # 7d 窗口内,均匀塞 100 个样本(每隔 some seconds),其中:
    #   60 BUSY, 20 OCCUPIED, 5 IDLE_R, 10 FREE, 5 UNREACH
    win = 7 * 86400
    states: list[tuple[int, str]] = []
    step = win // 100
    s = ["BUSY"] * 60 + ["OCCUPIED"] * 20 + ["IDLE_R"] * 5 + ["FREE"] * 10 + ["UNREACH"] * 5
    for i, st in enumerate(s):
        states.append((now - win + i * step + 1, st))
    await _insert_samples(pg_repo, h1, states)

    r = await client.get("/api/insights/utilization", params={"window": "7d"})
    assert r.status_code == 200
    j = r.json()
    assert j["window"] == "7d"
    assert j["summary"]["host_count"] == 1
    rows = j["rows"]
    assert len(rows) == 1
    row = rows[0]
    # online_n = 95, busy_pct = 60/95
    assert row["busy_pct"] == round(60 * 100 / 95, 1)
    assert row["occupancy_pct"] == round(80 * 100 / 95, 1)
    # waste = OCCUPIED + IDLE_R = 25/95
    assert row["waste_pct"] == round(25 * 100 / 95, 1)
    # online_pct = 95/100
    assert row["online_pct"] == 95.0


async def test_utilization_no_samples_returns_nulls(app_client, pg_repo):
    client, _ = app_client
    await _add_host(pg_repo, ssh_target="root@2.2.2.2", hostname="grumpy")
    r = await client.get("/api/insights/utilization", params={"window": "7d"})
    assert r.status_code == 200
    j = r.json()
    assert j["summary"]["host_count"] == 1
    row = j["rows"][0]
    assert row["busy_pct"] is None
    assert row["occupancy_pct"] is None
    assert row["online_pct"] == 0.0


async def test_utilization_facet_filter(app_client, pg_repo):
    client, _ = app_client
    await _add_host(
        pg_repo, ssh_target="root@3.3.3.3", hostname="prod-1", category="prod", tags=["a"]
    )
    await _add_host(
        pg_repo, ssh_target="root@4.4.4.4", hostname="dev-1", category="dev", tags=["b"]
    )

    r = await client.get(
        "/api/insights/utilization", params={"window": "7d", "category": "prod"}
    )
    assert r.status_code == 200
    rows = r.json()["rows"]
    assert len(rows) == 1
    assert rows[0]["hostname"] == "prod-1"

    r = await client.get(
        "/api/insights/utilization", params={"window": "7d", "tag": "b"}
    )
    rows = r.json()["rows"]
    assert len(rows) == 1
    assert rows[0]["hostname"] == "dev-1"


async def test_utilization_top_user_and_reboots(app_client, pg_repo):
    client, _ = app_client
    now = int(time.time())
    h = await _add_host(pg_repo, ssh_target="root@5.5.5.5", hostname="happy")
    # 两个 user;alice 时长更长
    await _insert_sessions(
        pg_repo,
        h,
        [
            {"user": "alice", "login_ts": now - 7200, "logout_ts": now - 3600},  # 1h
            {"user": "alice", "login_ts": now - 1800, "logout_ts": None},        # 0.5h+ 至 now
            {"user": "bob", "login_ts": now - 60, "logout_ts": None},            # 1min
        ],
    )
    await _insert_boots(pg_repo, h, [now - 3600, now - 1800])

    r = await client.get("/api/insights/utilization", params={"window": "7d"})
    row = r.json()["rows"][0]
    assert row["top_user"] == "alice"
    assert row["users_uniq"] == 2
    assert row["reboots"] == 2


async def test_heatmap_basic(app_client, pg_repo):
    client, _ = app_client
    now = int(time.time())
    h = await _add_host(pg_repo, ssh_target="root@6.6.6.6", hostname="sneezy")
    # 塞 4 条 BUSY + 1 条 FREE,落在 7d 窗口内的不同时间
    samples = [
        (now - 86400 * 3, "BUSY"),
        (now - 86400 * 2, "BUSY"),
        (now - 86400, "BUSY"),
        (now - 3600, "BUSY"),
        (now - 1800, "FREE"),
    ]
    await _insert_samples(pg_repo, h, samples)
    r = await client.get("/api/insights/heatmap", params={"window": "7d"})
    assert r.status_code == 200
    j = r.json()
    assert "cells" in j
    # 至少有数据
    assert len(j["cells"]) >= 1
    # 每 cell 形状
    for c in j["cells"]:
        assert 1 <= c["dow"] <= 7
        assert 0 <= c["hour"] <= 23
        assert (c["occupancy_pct"] is None) or (0.0 <= c["occupancy_pct"] <= 100.0)


async def test_report_markdown_includes_sections(app_client, pg_repo):
    client, _ = app_client
    now = int(time.time())
    h = await _add_host(pg_repo, ssh_target="root@7.7.7.7", hostname="dopey")
    await _insert_samples(
        pg_repo,
        h,
        [
            (now - 86400, "BUSY"),
            (now - 3600, "BUSY"),
            (now - 1800, "FREE"),
        ],
    )
    await _insert_sessions(
        pg_repo,
        h,
        [{"user": "alice", "login_ts": now - 3600, "logout_ts": None}],
    )
    r = await client.get("/api/insights/report", params={"window": "7d"})
    assert r.status_code == 200
    j = r.json()
    md = j["markdown"]
    for token in (
        "DUT Pulse 周报",
        "## 全池摘要",
        "## Top 5 最忙",
        "## Top 5 最闲",
        "## Top 5 重度使用者",
        "alice",
        "## 时段热力",
    ):
        assert token in md


async def test_invalid_window_returns_422(app_client, pg_repo):
    client, _ = app_client
    r = await client.get("/api/insights/utilization", params={"window": "90d"})
    assert r.status_code == 422


async def test_utilization_returns_top_users(app_client, pg_repo):
    client, _ = app_client
    now = int(time.time())
    h1 = await _add_host(pg_repo, ssh_target="root@8.8.8.8", hostname="x1")
    h2 = await _add_host(pg_repo, ssh_target="root@9.9.9.9", hostname="x2")
    # alice 跨两台、累计时长更长
    await _insert_sessions(
        pg_repo,
        h1,
        [{"user": "alice", "login_ts": now - 7200, "logout_ts": now - 3600}],
    )
    await _insert_sessions(
        pg_repo,
        h2,
        [
            {"user": "alice", "login_ts": now - 1800, "logout_ts": None},
            {"user": "bob", "login_ts": now - 60, "logout_ts": None},
        ],
    )
    r = await client.get("/api/insights/utilization", params={"window": "7d"})
    j = r.json()
    assert "top_users" in j
    tus = j["top_users"]
    assert len(tus) >= 1
    assert tus[0]["user"] == "alice"
    assert tus[0]["host_count"] == 2
    assert tus[0]["session_sec"] > 0


async def test_daily_basic(app_client, pg_repo):
    client, _ = app_client
    now = int(time.time())
    h = await _add_host(pg_repo, ssh_target="root@192.0.2.13", hostname="d1")
    # 塞 7 天每天一条 BUSY
    samples = [(now - 86400 * d, "BUSY") for d in range(1, 6)]
    await _insert_samples(pg_repo, h, samples)
    r = await client.get("/api/insights/daily", params={"window": "7d"})
    assert r.status_code == 200
    j = r.json()
    assert j["window"] == "7d"
    assert "tz" in j
    assert isinstance(j["days"], list)
    assert len(j["days"]) >= 1
    for p in j["days"]:
        assert isinstance(p["date"], str) and len(p["date"]) == 10  # YYYY-MM-DD
        assert (p["busy_pct"] is None) or (0.0 <= p["busy_pct"] <= 100.0)


async def test_daily_invalid_window(app_client, pg_repo):
    client, _ = app_client
    r = await client.get("/api/insights/daily", params={"window": "bogus"})
    assert r.status_code == 422
