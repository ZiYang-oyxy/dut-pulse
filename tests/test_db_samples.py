from __future__ import annotations

import sqlite3

import pytest

from backend.db import add_host, init_db, insert_sample, latest_sample
from backend.models import HostIn, SampleIn


def _h(conn) -> int:
    return add_host(conn, HostIn(hostname="h", ssh_target="root@x")).id


def _s(**over) -> SampleIn:
    base = dict(ts=1000, reachable=True, state="FREE", load_5m=0.5, nproc=10, load_ratio=0.05)
    base.update(over)
    return SampleIn(**base)


def test_insert_and_latest() -> None:
    conn = init_db(":memory:")
    hid = _h(conn)
    insert_sample(conn, hid, _s(ts=1000, state="FREE"))
    insert_sample(conn, hid, _s(ts=2000, state="BUSY", load_ratio=0.9))
    s = latest_sample(conn, hid)
    assert s is not None and s.ts == 2000 and s.state == "BUSY"


def test_latest_none_when_no_samples() -> None:
    conn = init_db(":memory:")
    hid = _h(conn)
    assert latest_sample(conn, hid) is None


def test_unreach_sample_with_nulls() -> None:
    conn = init_db(":memory:")
    hid = _h(conn)
    insert_sample(
        conn,
        hid,
        SampleIn(ts=1, reachable=False, state="UNREACH", error="timeout"),
    )
    s = latest_sample(conn, hid)
    assert s is not None and s.state == "UNREACH" and s.load_5m is None
    assert s.error == "timeout" and s.reachable is False


def test_invalid_state_raises() -> None:
    conn = init_db(":memory:")
    hid = _h(conn)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO samples(host_id, ts, reachable, state) VALUES(?,?,?,?)",
            (hid, 1, 1, "BOGUS"),
        )
