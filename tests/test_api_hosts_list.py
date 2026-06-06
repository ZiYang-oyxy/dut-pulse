"""GET /api/hosts —— list + filters + heatmap."""

from __future__ import annotations

import time

import pytest

from tests._seed import open_db, seed_host, seed_sample, seed_session


def _now() -> int:
    return int(time.time())


@pytest.mark.asyncio
async def test_list_empty(api_client) -> None:
    client, _, _, _ = api_client
    r = await client.get("/api/hosts")
    assert r.status_code == 200
    body = r.json()
    assert body["hosts"] == []
    assert body["total"] == 0


@pytest.mark.asyncio
async def test_list_default_window_24_buckets(api_client) -> None:
    client, _, db_path, _ = api_client
    conn = open_db(db_path)
    try:
        hid = seed_host(conn, hostname="h1", ssh_target="root@1.1.1.1", tags=["nvidia"])
        seed_sample(conn, hid, ts=_now() - 5, state="FREE", load_ratio=0.05, load_5m=2.0, nproc=8)
        seed_session(conn, hid, login_ts=_now() - 60)
    finally:
        conn.close()

    r = await client.get("/api/hosts")
    body = r.json()
    assert len(body["hosts"]) == 1
    h = body["hosts"][0]
    assert h["hostname"] == "h1"
    assert h["state"] == "FREE"
    assert h["stale"] is False
    assert len(h["heatmap"]) == 24
    assert h["current"]["load_ratio"] == 0.05
    # CPU 繁忙度由 load_5m/nproc 折算:2.0/8*100 = 25.0
    assert h["current"]["cpu_busy_pct"] == 25.0
    assert h["current"]["mem_used_pct"] == 5.0
    assert h["tags"] == ["nvidia"]
    # 单条 FREE 样本 → 空置率 100%；一条 60s 前登录落最右桶
    assert h["vacancy_rate"] == 1.0
    assert len(h["login_heatmap"]) == 24
    assert h["login_heatmap"][-1] == 1


@pytest.mark.asyncio
async def test_list_login_heatmap_matches_window(api_client) -> None:
    client, _, db_path, _ = api_client
    conn = open_db(db_path)
    try:
        hid = seed_host(conn)
        seed_sample(conn, hid, ts=_now(), state="FREE")
        seed_session(conn, hid, login_ts=_now() - 60)
    finally:
        conn.close()

    r = await client.get("/api/hosts?window=30d")
    h = r.json()["hosts"][0]
    # login_heatmap 桶数随 window 与 heatmap 一致
    assert len(h["login_heatmap"]) == 30
    assert len(h["heatmap"]) == 30


@pytest.mark.asyncio
async def test_list_vacancy_rate_none_when_no_reachable(api_client) -> None:
    client, _, db_path, _ = api_client
    conn = open_db(db_path)
    try:
        hid = seed_host(conn)
        seed_sample(conn, hid, ts=_now(), state="UNREACH", reachable=False)
    finally:
        conn.close()

    r = await client.get("/api/hosts")
    h = r.json()["hosts"][0]
    assert h["vacancy_rate"] is None


@pytest.mark.asyncio
async def test_list_window_7d_84_buckets(api_client) -> None:
    client, _, db_path, _ = api_client
    conn = open_db(db_path)
    try:
        hid = seed_host(conn)
        seed_sample(conn, hid, ts=_now(), state="FREE")
        seed_session(conn, hid, login_ts=_now() - 60)
    finally:
        conn.close()

    r = await client.get("/api/hosts?window=7d")
    body = r.json()
    assert len(body["hosts"][0]["heatmap"]) == 84


@pytest.mark.asyncio
async def test_list_invalid_window_422(api_client) -> None:
    client, _, _, _ = api_client
    r = await client.get("/api/hosts?window=lol")
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_list_filter_category(api_client) -> None:
    client, _, db_path, _ = api_client
    conn = open_db(db_path)
    try:
        a = seed_host(conn, hostname="a", ssh_target="root@1.1.1.1", category="zhly")
        b = seed_host(conn, hostname="b", ssh_target="root@2.2.2.2", category="other")
        seed_sample(conn, a, ts=_now(), state="FREE")
        seed_sample(conn, b, ts=_now(), state="FREE")
    finally:
        conn.close()

    r = await client.get("/api/hosts?category=zhly")
    names = [h["hostname"] for h in r.json()["hosts"]]
    assert names == ["a"]


@pytest.mark.asyncio
async def test_list_filter_group(api_client) -> None:
    client, _, db_path, _ = api_client
    conn = open_db(db_path)
    try:
        a = seed_host(conn, hostname="a", ssh_target="root@1.1.1.1", group_name="ai")
        b = seed_host(conn, hostname="b", ssh_target="root@2.2.2.2", group_name="infra")
        seed_sample(conn, a, ts=_now(), state="FREE")
        seed_sample(conn, b, ts=_now(), state="FREE")
    finally:
        conn.close()

    r = await client.get("/api/hosts?group=ai")
    names = [h["hostname"] for h in r.json()["hosts"]]
    assert names == ["a"]


@pytest.mark.asyncio
async def test_list_filter_tag(api_client) -> None:
    client, _, db_path, _ = api_client
    conn = open_db(db_path)
    try:
        seed_host(conn, hostname="a", ssh_target="root@1.1.1.1", tags=["nvidia", "big-mem"])
        seed_host(conn, hostname="b", ssh_target="root@2.2.2.2", tags=["amd"])
        seed_host(conn, hostname="c", ssh_target="root@3.3.3.3", tags=[])
    finally:
        conn.close()

    r = await client.get("/api/hosts?tag=nvidia")
    names = [h["hostname"] for h in r.json()["hosts"]]
    assert names == ["a"]


@pytest.mark.asyncio
async def test_list_filter_multi_tag_or(api_client) -> None:
    client, _, db_path, _ = api_client
    conn = open_db(db_path)
    try:
        seed_host(conn, hostname="a", ssh_target="root@1.1.1.1", tags=["nvidia"])
        seed_host(conn, hostname="b", ssh_target="root@2.2.2.2", tags=["amd"])
        seed_host(conn, hostname="c", ssh_target="root@3.3.3.3", tags=["intel"])
    finally:
        conn.close()

    r = await client.get("/api/hosts?tag=nvidia&tag=amd")
    names = {h["hostname"] for h in r.json()["hosts"]}
    assert names == {"a", "b"}
    # 未匹配的主机不应返回
    assert "c" not in names


@pytest.mark.asyncio
async def test_list_filter_q_substring(api_client) -> None:
    client, _, db_path, _ = api_client
    conn = open_db(db_path)
    try:
        seed_host(conn, hostname="lab-host-01", ssh_target="root@1.1.1.1")
        seed_host(conn, hostname="other", ssh_target="root@2.2.2.2")
    finally:
        conn.close()

    r = await client.get("/api/hosts?q=host")
    names = [h["hostname"] for h in r.json()["hosts"]]
    assert names == ["lab-host-01"]


@pytest.mark.asyncio
async def test_list_filter_state(api_client) -> None:
    client, _, db_path, _ = api_client
    conn = open_db(db_path)
    try:
        a = seed_host(conn, hostname="a", ssh_target="root@1.1.1.1")
        b = seed_host(conn, hostname="b", ssh_target="root@2.2.2.2")
        seed_sample(conn, a, ts=_now(), state="BUSY")
        seed_sample(conn, b, ts=_now(), state="FREE")
    finally:
        conn.close()

    r = await client.get("/api/hosts?state=BUSY")
    names = [h["hostname"] for h in r.json()["hosts"]]
    assert names == ["a"]


@pytest.mark.asyncio
async def test_list_filter_state_multi(api_client) -> None:
    """多值 state:?state=BUSY&state=FREE 走 IN 语义,任一命中即保留。"""
    client, _, db_path, _ = api_client
    conn = open_db(db_path)
    try:
        a = seed_host(conn, hostname="a", ssh_target="root@1.1.1.1")
        b = seed_host(conn, hostname="b", ssh_target="root@2.2.2.2")
        c = seed_host(conn, hostname="c", ssh_target="root@3.3.3.3")
        seed_sample(conn, a, ts=_now(), state="BUSY")
        seed_sample(conn, b, ts=_now(), state="FREE")
        seed_sample(conn, c, ts=_now(), state="OCCUPIED")
    finally:
        conn.close()

    r = await client.get("/api/hosts?state=BUSY&state=FREE")
    names = sorted(h["hostname"] for h in r.json()["hosts"])
    assert names == ["a", "b"]


@pytest.mark.asyncio
async def test_list_filter_state_unreach_keeps_no_sample_host(api_client) -> None:
    """state 过滤下推后:无 sample 的 host(cur_state=UNREACH)应被 state=UNREACH 命中,
    且其 heatmap/login_heatmap 正常为空(桶数对齐),vacancy 为 None。"""
    client, _, db_path, _ = api_client
    conn = open_db(db_path)
    try:
        never = seed_host(conn, hostname="never", ssh_target="root@1.1.1.1")
        busy = seed_host(conn, hostname="busy", ssh_target="root@2.2.2.2")
        seed_sample(conn, busy, ts=_now(), state="BUSY")
        _ = never
    finally:
        conn.close()

    r = await client.get("/api/hosts?state=UNREACH")
    hosts = r.json()["hosts"]
    assert [h["hostname"] for h in hosts] == ["never"]
    h = hosts[0]
    assert h["state"] == "UNREACH"
    assert len(h["heatmap"]) == 24
    assert all(v == "NONE" for v in h["heatmap"])
    assert len(h["login_heatmap"]) == 24
    assert h["vacancy_rate"] is None


@pytest.mark.asyncio
async def test_list_disabled_excluded(api_client) -> None:
    client, _, db_path, _ = api_client
    conn = open_db(db_path)
    try:
        seed_host(conn, hostname="on", ssh_target="root@1.1.1.1")
        seed_host(conn, hostname="off", ssh_target="root@2.2.2.2", enabled=False)
    finally:
        conn.close()

    r = await client.get("/api/hosts")
    names = [h["hostname"] for h in r.json()["hosts"]]
    assert names == ["on"]


@pytest.mark.asyncio
async def test_list_no_sample_yields_unreach_with_null_current(api_client) -> None:
    client, _, db_path, _ = api_client
    conn = open_db(db_path)
    try:
        seed_host(conn, hostname="never-sampled", ssh_target="root@1.1.1.1")
    finally:
        conn.close()

    r = await client.get("/api/hosts")
    body = r.json()
    assert body["hosts"][0]["state"] == "UNREACH"
    assert body["hosts"][0]["stale"] is True
    assert body["hosts"][0]["current"]["load_ratio"] is None


@pytest.mark.asyncio
async def test_list_stale_overlay_in_list(api_client) -> None:
    client, _, db_path, _ = api_client
    from backend.db import update_settings

    conn = open_db(db_path)
    try:
        update_settings(conn, {"stale_days": 7})
        a = seed_host(conn, hostname="fresh", ssh_target="root@1.1.1.1")
        b = seed_host(conn, hostname="stale", ssh_target="root@2.2.2.2")
        seed_sample(conn, a, ts=_now(), state="FREE")
        seed_sample(conn, b, ts=_now(), state="FREE")
        seed_session(conn, a, login_ts=_now() - 60)
        seed_session(conn, b, login_ts=_now() - 9 * 86400)
    finally:
        conn.close()

    r = await client.get("/api/hosts")
    by_name = {h["hostname"]: h for h in r.json()["hosts"]}
    assert by_name["fresh"]["stale"] is False
    assert by_name["stale"]["stale"] is True


@pytest.mark.asyncio
async def test_list_includes_jump_target(api_client) -> None:
    client, _, db_path, _ = api_client
    conn = open_db(db_path)
    try:
        seed_host(
            conn,
            hostname="via-jump",
            ssh_target="root@192.0.2.2",
            jump_target="jump@192.0.2.1",
        )
        seed_host(conn, hostname="direct", ssh_target="root@192.0.2.3")
    finally:
        conn.close()

    r = await client.get("/api/hosts")
    by_name = {h["hostname"]: h for h in r.json()["hosts"]}
    assert "jump_target" in by_name["via-jump"]
    assert by_name["via-jump"]["jump_target"] == "jump@192.0.2.1"
    assert by_name["direct"]["jump_target"] is None


@pytest.mark.asyncio
async def test_hosts_list_response_has_reboot_heatmap(api_client) -> None:
    """每个 host 必须含 reboot_heatmap 字段(默认空列表)。"""
    client, _, db_path, _ = api_client
    conn = open_db(db_path)
    try:
        hid = seed_host(conn)
        seed_sample(conn, hid, ts=_now(), state="FREE")
    finally:
        conn.close()

    resp = await client.get("/api/hosts?window=24h")
    assert resp.status_code == 200
    body = resp.json()
    for h in body["hosts"]:
        assert "reboot_heatmap" in h
        assert isinstance(h["reboot_heatmap"], list)
