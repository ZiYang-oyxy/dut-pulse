"""GET /api/hosts/{id} —— detail."""

from __future__ import annotations

import time

import pytest

from tests._seed import (
    open_db,
    seed_host,
    seed_sample,
    seed_session,
    seed_state_change,
)


def _now() -> int:
    return int(time.time())


@pytest.mark.asyncio
async def test_detail_404_when_host_missing(api_client) -> None:
    client, _, _, _ = api_client
    r = await client.get("/api/hosts/999")
    assert r.status_code == 404
    body = r.json()
    assert body["error"] == "host not found"
    assert "trace_id" in body


@pytest.mark.asyncio
async def test_detail_basic_shape(api_client) -> None:
    client, _, db_path, _ = api_client
    conn = open_db(db_path)
    try:
        hid = seed_host(conn, hostname="h1", ssh_target="root@1.1.1.1", tags=["nvidia"])
        seed_sample(
            conn,
            hid,
            ts=_now(),
            state="FREE",
            load_ratio=0.05,
            load_5m=4.0,
            nproc=8,
            active_users=1,
            disk_root_pct=10,
            mem_used_pct=42.0,
        )
        seed_session(conn, hid, login_ts=_now() - 60)
    finally:
        conn.close()

    r = await client.get(f"/api/hosts/{hid}")
    assert r.status_code == 200
    body = r.json()
    assert set(body.keys()) == {"host", "kpi", "reasons", "timeline", "sessions"}
    assert isinstance(body["reasons"], list)
    assert body["host"]["hostname"] == "h1"
    assert body["host"]["state"] == "FREE"
    # 对外字段是 category/group,旧的 lab/team 已消失
    assert "category" in body["host"]
    assert "group" in body["host"]
    assert "lab" not in body["host"]
    assert "team" not in body["host"]
    assert body["kpi"]["load_ratio"] == 0.05
    assert body["kpi"]["disk_root_pct"] == 10
    assert body["kpi"]["disk_root_free_gb"] is None
    # CPU 繁忙度由 load_5m/nproc 折算:4.0/8*100 = 50.0
    assert body["kpi"]["cpu_busy_pct"] == 50.0
    assert body["kpi"]["mem_used_pct"] == 42.0


@pytest.mark.asyncio
async def test_detail_kpi_window_counts_logins_and_unique_users(api_client) -> None:
    client, _, db_path, _ = api_client
    conn = open_db(db_path)
    try:
        hid = seed_host(conn)
        seed_sample(conn, hid, ts=_now(), state="OCCUPIED")
        seed_session(conn, hid, user="alice", tty="pts/0", login_ts=_now() - 3600)
        seed_session(conn, hid, user="alice", tty="pts/1", login_ts=_now() - 7200)
        seed_session(conn, hid, user="bob", tty="pts/2", login_ts=_now() - 1800)
        seed_session(conn, hid, user="ghost", tty="pts/9", login_ts=_now() - 10 * 86400)
    finally:
        conn.close()

    r = await client.get(f"/api/hosts/{hid}?window=7d")
    body = r.json()
    assert body["kpi"]["logins_7d"] == 3
    assert body["kpi"]["users_7d"] == 2


@pytest.mark.asyncio
async def test_detail_timeline_segments_compose_correctly(api_client) -> None:
    client, _, db_path, _ = api_client
    conn = open_db(db_path)
    try:
        hid = seed_host(conn)
        seed_sample(conn, hid, ts=_now(), state="FREE")
        t0 = _now() - 1200
        seed_state_change(conn, hid, t0, None, "FREE")
        seed_state_change(conn, hid, t0 + 600, "FREE", "BUSY")
        seed_state_change(conn, hid, t0 + 900, "BUSY", "FREE")
    finally:
        conn.close()

    r = await client.get(f"/api/hosts/{hid}?window=24h")
    timeline = r.json()["timeline"]
    assert len(timeline) == 3
    assert [seg["state"] for seg in timeline] == ["FREE", "BUSY", "FREE"]
    assert timeline[0]["duration_sec"] == 600
    assert timeline[1]["duration_sec"] == 300
    assert timeline[2]["duration_sec"] >= 300


@pytest.mark.asyncio
async def test_detail_timeline_aggregates_fragments_for_30d(api_client) -> None:
    """30d 窗口下,亚分钟级状态抖动应被合并/吸收,避免前端 SVG 万节点渲染。"""
    client, _, db_path, _ = api_client
    conn = open_db(db_path)
    try:
        hid = seed_host(conn)
        seed_sample(conn, hid, ts=_now(), state="FREE")
        t0 = _now() - 25 * 86400
        # 1500 条 30s 抖动:FREE/BUSY 交替(短于 30d 阈值 1440s,应被吸收)
        for i in range(1500):
            seed_state_change(
                conn,
                hid,
                t0 + i * 30,
                "BUSY" if i % 2 else "FREE",
                "FREE" if i % 2 else "BUSY",
            )
    finally:
        conn.close()

    r = await client.get(f"/api/hosts/{hid}?window=30d")
    timeline = r.json()["timeline"]
    # 抖动被吸收后应远少于原始段数,且不超过硬上限
    assert len(timeline) <= 1000
    assert len(timeline) < 100
    # 相邻段不应同状态
    for a, b in zip(timeline, timeline[1:], strict=False):
        assert a["state"] != b["state"]


@pytest.mark.asyncio
async def test_detail_sessions_limit_10_and_alive_flag(api_client) -> None:
    client, _, db_path, _ = api_client
    conn = open_db(db_path)
    try:
        hid = seed_host(conn)
        seed_sample(conn, hid, ts=_now(), state="OCCUPIED")
        for i in range(12):
            seed_session(
                conn,
                hid,
                user=f"u{i}",
                tty=f"pts/{i}",
                login_ts=_now() - (i + 1) * 60,
                logout_ts=None if i == 0 else _now() - i * 60 + 30,
            )
    finally:
        conn.close()

    r = await client.get(f"/api/hosts/{hid}")
    sess = r.json()["sessions"]
    assert len(sess) == 10
    assert sess[0]["alive"] is True
    assert sess[1]["alive"] is False
    assert sess[0]["duration_sec"] >= 60


@pytest.mark.asyncio
async def test_detail_invalid_window_422(api_client) -> None:
    client, _, db_path, _ = api_client
    conn = open_db(db_path)
    try:
        hid = seed_host(conn)
    finally:
        conn.close()

    r = await client.get(f"/api/hosts/{hid}?window=lol")
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_detail_includes_jump_target(api_client) -> None:
    client, _, db_path, _ = api_client
    conn = open_db(db_path)
    try:
        hid_jump = seed_host(
            conn,
            hostname="via-jump",
            ssh_target="root@192.0.2.2",
            jump_target="jump@192.0.2.1",
        )
        hid_direct = seed_host(conn, hostname="direct", ssh_target="root@192.0.2.3")
        seed_sample(conn, hid_jump, ts=_now(), state="FREE")
        seed_sample(conn, hid_direct, ts=_now(), state="FREE")
    finally:
        conn.close()

    r = await client.get(f"/api/hosts/{hid_jump}")
    body = r.json()
    assert "jump_target" in body["host"]
    assert body["host"]["jump_target"] == "jump@192.0.2.1"

    r2 = await client.get(f"/api/hosts/{hid_direct}")
    assert r2.json()["host"]["jump_target"] is None
