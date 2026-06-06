"""GET /api/hosts pagination — limit / offset / total."""

from __future__ import annotations

import time

import pytest

from tests._seed import open_db, seed_host, seed_sample


def _seed_n(db_path: str, n: int) -> None:
    conn = open_db(db_path)
    try:
        ts = int(time.time())
        for i in range(n):
            hid = seed_host(
                conn, hostname=f"h{i:03d}", ssh_target=f"root@10.0.0.{i + 1}"
            )
            seed_sample(conn, hid, ts=ts, state="FREE")
    finally:
        conn.close()


@pytest.mark.asyncio
async def test_limit_offset_and_total(api_client) -> None:
    client, _, db_path, _ = api_client
    _seed_n(db_path, 50)

    r = await client.get("/api/hosts?limit=10&offset=0")
    body = r.json()
    assert len(body["hosts"]) == 10
    assert body["total"] == 50
    assert body["limit"] == 10
    assert body["offset"] == 0

    r2 = await client.get("/api/hosts?limit=10&offset=45")
    body2 = r2.json()
    assert len(body2["hosts"]) == 5
    assert body2["total"] == 50

    # offset beyond total
    r3 = await client.get("/api/hosts?limit=10&offset=100")
    body3 = r3.json()
    assert body3["hosts"] == []
    assert body3["total"] == 50


@pytest.mark.asyncio
async def test_default_limit_offset(api_client) -> None:
    """No params: default limit=200, offset=0; total reflects filtered count."""
    client, _, db_path, _ = api_client
    _seed_n(db_path, 5)
    r = await client.get("/api/hosts")
    body = r.json()
    assert body["total"] == 5
    assert body["limit"] == 200
    assert body["offset"] == 0
    assert len(body["hosts"]) == 5


@pytest.mark.asyncio
async def test_pagination_after_state_filter(api_client) -> None:
    """total is post-state-filter count, not raw enabled-host count."""
    client, _, db_path, _ = api_client
    conn = open_db(db_path)
    try:
        ts = int(time.time())
        for i in range(6):
            hid = seed_host(conn, hostname=f"b{i}", ssh_target=f"root@1.0.0.{i + 1}")
            seed_sample(conn, hid, ts=ts, state="BUSY")
        for i in range(4):
            hid = seed_host(conn, hostname=f"f{i}", ssh_target=f"root@2.0.0.{i + 1}")
            seed_sample(conn, hid, ts=ts, state="FREE")
    finally:
        conn.close()

    r = await client.get("/api/hosts?state=BUSY&limit=3&offset=0")
    body = r.json()
    assert body["total"] == 6
    assert len(body["hosts"]) == 3
    assert all(h["state"] == "BUSY" for h in body["hosts"])
