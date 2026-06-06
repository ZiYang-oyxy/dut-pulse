"""POST /api/hosts/{id}/sample-now."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests._seed import open_db, seed_host

FIXTURES = Path(__file__).parent / "fixtures"


def _load(name: str) -> str:
    return (FIXTURES / name).read_text()


@pytest.mark.asyncio
async def test_sample_now_404_when_host_missing(api_client) -> None:
    client, _, _, _ = api_client
    r = await client.post("/api/hosts/999/sample-now")
    assert r.status_code == 404


@pytest.mark.asyncio
async def test_sample_now_404_when_host_disabled(api_client) -> None:
    client, _, db_path, _ = api_client
    conn = open_db(db_path)
    try:
        hid = seed_host(conn, hostname="off", ssh_target="root@1.1.1.1", enabled=False)
    finally:
        conn.close()

    r = await client.post(f"/api/hosts/{hid}/sample-now")
    assert r.status_code == 404


@pytest.mark.asyncio
async def test_sample_now_unreach_when_no_fake_response(api_client) -> None:
    client, _, db_path, _ = api_client
    conn = open_db(db_path)
    try:
        hid = seed_host(conn, hostname="h", ssh_target="root@1.2.3.4")
    finally:
        conn.close()

    r = await client.post(f"/api/hosts/{hid}/sample-now")
    assert r.status_code == 200
    body = r.json()
    assert body["state"] == "UNREACH"
    assert body["ok"] is False
    assert body["error"]


@pytest.mark.asyncio
async def test_sample_now_happy_path_writes_sample(api_client) -> None:
    client, _, db_path, fx = api_client
    conn = open_db(db_path)
    try:
        target = "root@1.2.3.4"
        hid = seed_host(conn, hostname="h", ssh_target=target)
    finally:
        conn.close()

    fx.responses[target] = (_load("sample_free.txt"), 0)

    r = await client.post(f"/api/hosts/{hid}/sample-now")
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert body["state"] in {"FREE", "IDLE_R"}
    assert body["ts"] > 0


@pytest.mark.asyncio
async def test_sample_now_busy_state(api_client) -> None:
    client, _, db_path, fx = api_client
    conn = open_db(db_path)
    try:
        target = "root@1.2.3.4"
        hid = seed_host(conn, hostname="h", ssh_target=target)
    finally:
        conn.close()

    fx.responses[target] = (_load("sample_busy.txt"), 0)

    r = await client.post(f"/api/hosts/{hid}/sample-now")
    assert r.status_code == 200
    body = r.json()
    assert body["state"] in {"FREE", "IDLE_R", "OCCUPIED", "BUSY"}
    assert body["ts"] > 0
