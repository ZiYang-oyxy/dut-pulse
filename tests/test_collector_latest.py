"""Collector writes the host_latest projection on every sample."""

from __future__ import annotations

from pathlib import Path

import pytest

from backend.collector import sample_one
from backend.db import add_host, get_host, get_host_latest_map, init_db, latest_sample
from backend.models import HostIn
from backend.settings_defaults import DEFAULTS
from backend.ssh_runner import FakeSshExecutor

FIXTURES = Path(__file__).parent / "fixtures"


def _load(name: str) -> str:
    return (FIXTURES / name).read_text()


def _h(conn) -> int:
    return add_host(conn, HostIn(hostname="dut", ssh_target="root@1.1.1.1")).id


@pytest.mark.asyncio
async def test_sample_one_upserts_projection_matches_latest_sample() -> None:
    conn = init_db(":memory:")
    hid = _h(conn)
    host = get_host(conn, hid)
    fx = FakeSshExecutor({"root@1.1.1.1": (_load("sample_busy.txt"), 0)})
    await sample_one(host, fx, conn, dict(DEFAULTS), now=1_700_000_000)

    s = latest_sample(conn, hid)
    m = get_host_latest_map(conn, [hid])
    assert hid in m
    proj = m[hid]
    assert proj["state"] == s.state
    assert proj["ts"] == s.ts
    assert bool(proj["reachable"]) is bool(s.reachable)
    assert proj["load_5m"] == s.load_5m
    assert proj["nproc"] == s.nproc
    assert proj["load_ratio"] == s.load_ratio
    assert proj["disk_root_pct"] == s.disk_root_pct
    assert proj["mem_used_pct"] == s.mem_used_pct
    assert proj["active_users"] == s.active_users
    assert proj["min_idle_sec"] == s.min_idle_sec
    assert proj["top_user"] == s.top_user
    assert proj["top_user_from"] == s.top_user_from


@pytest.mark.asyncio
async def test_sample_one_overwrites_projection_on_state_change() -> None:
    conn = init_db(":memory:")
    hid = _h(conn)
    host = get_host(conn, hid)
    # First a busy sample, then a free one — projection should reflect the latest.
    fx = FakeSshExecutor({"root@1.1.1.1": (_load("sample_busy.txt"), 0)})
    await sample_one(host, fx, conn, dict(DEFAULTS), now=1_700_000_000)
    fx2 = FakeSshExecutor({"root@1.1.1.1": (_load("sample_free.txt"), 0)})
    await sample_one(host, fx2, conn, dict(DEFAULTS), now=1_700_000_060)

    m = get_host_latest_map(conn, [hid])
    assert m[hid]["ts"] == 1_700_000_060
    # Only one row per host.
    assert conn.execute("SELECT COUNT(*) FROM host_latest").fetchone()[0] == 1


@pytest.mark.asyncio
async def test_sample_one_unreachable_writes_unreach_projection() -> None:
    conn = init_db(":memory:")
    hid = _h(conn)
    host = get_host(conn, hid)
    # Non-zero exit triggers reachable=False path (not the fatal try/except).
    fx = FakeSshExecutor({"root@1.1.1.1": ("", 255)})
    await sample_one(host, fx, conn, dict(DEFAULTS), now=1_700_000_000)
    m = get_host_latest_map(conn, [hid])
    assert m[hid]["state"] == "UNREACH"
    assert m[hid]["reachable"] == 0
