"""GET /api/summary —— 5 状态 + STALE 计数。"""

from __future__ import annotations

import pytest

from backend.db import update_settings
from tests._seed import open_db, seed_host, seed_sample, seed_session


@pytest.mark.asyncio
async def test_summary_empty_db(api_client) -> None:
    client, _, _, _ = api_client
    r = await client.get("/api/summary")
    assert r.status_code == 200
    body = r.json()
    assert body["last_sample_ts"] is None
    assert body["total"] == 0
    assert body["counts"] == {
        "BUSY": 0,
        "OCCUPIED": 0,
        "IDLE_R": 0,
        "FREE": 0,
        "UNREACH": 0,
        "STALE": 0,
    }


@pytest.mark.asyncio
async def test_summary_five_states_one_each(api_client) -> None:
    client, _, db_path, _ = api_client
    conn = open_db(db_path)
    try:
        states = ["BUSY", "OCCUPIED", "IDLE_R", "FREE", "UNREACH"]
        ts = 1_700_000_000
        for i, st in enumerate(states):
            hid = seed_host(conn, hostname=f"h{i}", ssh_target=f"root@{i}.{i}.{i}.{i}")
            seed_sample(conn, hid, ts=ts, state=st, reachable=(st != "UNREACH"))
            seed_session(conn, hid, login_ts=ts - 60, tty=f"pts/{i}")
    finally:
        conn.close()

    r = await client.get("/api/summary")
    body = r.json()
    assert body["total"] == 5
    assert body["last_sample_ts"] == ts
    assert body["counts"]["BUSY"] == 1
    assert body["counts"]["OCCUPIED"] == 1
    assert body["counts"]["IDLE_R"] == 1
    assert body["counts"]["FREE"] == 1
    assert body["counts"]["UNREACH"] == 1
    assert body["counts"]["STALE"] == 0


@pytest.mark.asyncio
async def test_summary_stale_overlay(api_client) -> None:
    client, _, db_path, _ = api_client
    conn = open_db(db_path)
    try:
        update_settings(conn, {"stale_days": 7})
        now = 1_700_000_000
        h1 = seed_host(conn, hostname="h1", ssh_target="root@1.1.1.1")
        seed_sample(conn, h1, ts=now, state="FREE")
        seed_session(conn, h1, login_ts=now - 3600)
        h2 = seed_host(conn, hostname="h2", ssh_target="root@2.2.2.2")
        seed_sample(conn, h2, ts=now, state="FREE")
        seed_session(conn, h2, login_ts=now - 9 * 86400)
        h3 = seed_host(conn, hostname="h3", ssh_target="root@3.3.3.3")
        seed_sample(conn, h3, ts=now, state="FREE")
    finally:
        conn.close()

    r = await client.get("/api/summary")
    body = r.json()
    assert body["counts"]["FREE"] == 3
    assert body["counts"]["STALE"] == 2
    assert body["total"] == 3


@pytest.mark.asyncio
async def test_summary_disabled_excluded(api_client) -> None:
    client, _, db_path, _ = api_client
    conn = open_db(db_path)
    try:
        h_on = seed_host(conn, hostname="on", ssh_target="root@1.1.1.1")
        h_off = seed_host(conn, hostname="off", ssh_target="root@2.2.2.2", enabled=False)
        seed_sample(conn, h_on, ts=1000, state="BUSY")
        seed_sample(conn, h_off, ts=1000, state="BUSY")
        seed_session(conn, h_on, login_ts=999)
    finally:
        conn.close()

    r = await client.get("/api/summary")
    body = r.json()
    assert body["total"] == 1
    assert body["counts"]["BUSY"] == 1


@pytest.mark.asyncio
async def test_summary_uses_latest_per_host(api_client) -> None:
    client, _, db_path, _ = api_client
    conn = open_db(db_path)
    try:
        hid = seed_host(conn, hostname="h", ssh_target="root@1.1.1.1")
        seed_sample(conn, hid, ts=1000, state="BUSY")
        seed_sample(conn, hid, ts=2000, state="FREE")
        seed_session(conn, hid, login_ts=1999)
    finally:
        conn.close()

    r = await client.get("/api/summary")
    body = r.json()
    assert body["counts"]["FREE"] == 1
    assert body["counts"]["BUSY"] == 0
    assert body["last_sample_ts"] == 2000


@pytest.mark.asyncio
async def test_facets_empty_db(api_client) -> None:
    client, _, _, _ = api_client
    r = await client.get("/api/facets")
    assert r.status_code == 200
    assert r.json() == {"categories": [], "groups": [], "tags": []}


@pytest.mark.asyncio
async def test_facets_collects_full_set_irrespective_of_filters(api_client) -> None:
    """facets 必须返回全集 —— 这是修复「选了 fpga 后 haps 消失」的关键。"""
    client, _, db_path, _ = api_client
    conn = open_db(db_path)
    try:
        seed_host(
            conn,
            hostname="a",
            ssh_target="root@1.1.1.1",
            category="fpga",
            group_name="ai",
            tags=["v100", "cuda12"],
        )
        seed_host(
            conn,
            hostname="b",
            ssh_target="root@2.2.2.2",
            category="haps",
            group_name="infra",
            tags=["amd"],
        )
    finally:
        conn.close()

    r = await client.get("/api/facets")
    body = r.json()
    assert body["categories"] == ["fpga", "haps"]
    assert body["groups"] == ["ai", "infra"]
    assert body["tags"] == ["amd", "cuda12", "v100"]
