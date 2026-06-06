from __future__ import annotations

from backend.db import add_host, init_db, list_state_changes, record_state_change
from backend.models import HostIn


def test_record_and_list() -> None:
    conn = init_db(":memory:")
    hid = add_host(conn, HostIn(hostname="h", ssh_target="root@x")).id
    record_state_change(conn, hid, 1000, None, "FREE")
    record_state_change(conn, hid, 2000, "FREE", "BUSY", who="alice")
    rows = list_state_changes(conn, hid)
    assert [r["ts"] for r in rows] == [2000, 1000]
    assert rows[0]["who"] == "alice"
    assert rows[1]["from_state"] is None


def test_list_since_filter() -> None:
    conn = init_db(":memory:")
    hid = add_host(conn, HostIn(hostname="h", ssh_target="root@x")).id
    for ts in (100, 200, 300):
        record_state_change(conn, hid, ts, None, "FREE")
    rows = list_state_changes(conn, hid, since=200)
    assert {r["ts"] for r in rows} == {200, 300}
