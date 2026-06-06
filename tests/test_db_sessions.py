from __future__ import annotations

from backend.db import (
    add_host,
    init_db,
    latest_login_ts,
    mark_open_sessions_closed,
    recent_sessions,
    upsert_session,
)
from backend.models import HostIn


def _hid(conn) -> int:
    return add_host(conn, HostIn(hostname="h", ssh_target="root@x")).id


def test_upsert_idempotent_and_latest() -> None:
    conn = init_db(":memory:")
    hid = _hid(conn)
    upsert_session(conn, hid, "root", "1.2.3.4", "pts/0", 1000, None)
    upsert_session(conn, hid, "root", "1.2.3.4", "pts/0", 1000, 1500)
    upsert_session(conn, hid, "root", "1.2.3.4", "pts/1", 2000, None)
    rows = recent_sessions(conn, hid)
    assert len(rows) == 2
    assert latest_login_ts(conn, hid) == 2000
    closed = next(r for r in rows if r["tty"] == "pts/0")
    assert closed["logout_ts"] == 1500


def test_mark_open_sessions_closed() -> None:
    conn = init_db(":memory:")
    hid = _hid(conn)
    upsert_session(conn, hid, "a", None, "pts/0", 100, None)
    upsert_session(conn, hid, "b", None, "pts/1", 200, None)
    upsert_session(conn, hid, "c", None, "pts/2", 50, 80)
    n = mark_open_sessions_closed(conn, hid, ts=300)
    assert n == 2
    rows = recent_sessions(conn, hid)
    assert all(r["logout_ts"] is not None for r in rows)


def test_latest_login_ts_none_when_empty() -> None:
    conn = init_db(":memory:")
    hid = _hid(conn)
    assert latest_login_ts(conn, hid) is None
