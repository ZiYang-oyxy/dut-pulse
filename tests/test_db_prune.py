from __future__ import annotations

from backend.db import (
    add_host,
    init_db,
    insert_sample,
    prune_old_data,
    record_state_change,
    upsert_session,
)
from backend.models import HostIn, SampleIn


def _hid(conn) -> int:
    return add_host(conn, HostIn(hostname="h", ssh_target="root@x")).id


def _ins(conn, hid, ts, raw=None) -> None:
    insert_sample(
        conn,
        hid,
        SampleIn(
            ts=ts,
            reachable=True,
            state="FREE",
            load_5m=0.1,
            nproc=4,
            load_ratio=0.025,
            raw_excerpt=raw,
        ),
    )


def test_deletes_old_samples_keeps_recent() -> None:
    conn = init_db(":memory:")
    hid = _hid(conn)
    now = 100 * 86400
    _ins(conn, hid, ts=now - 100 * 86400)
    _ins(conn, hid, ts=now - 80 * 86400)
    _ins(conn, hid, ts=now)
    r = prune_old_data(conn, retention_days=90, raw_excerpt_keep_hours=24, now=now)
    assert r.deleted_samples == 1
    assert conn.execute("SELECT COUNT(*) FROM samples").fetchone()[0] == 2


def test_strips_old_raw_excerpt() -> None:
    conn = init_db(":memory:")
    hid = _hid(conn)
    now = 1_000_000
    _ins(conn, hid, ts=now - 48 * 3600, raw="OLD")
    _ins(conn, hid, ts=now - 1 * 3600, raw="NEW")
    r = prune_old_data(conn, retention_days=90, raw_excerpt_keep_hours=24, now=now)
    assert r.stripped_raw == 1
    rows = conn.execute("SELECT ts, raw_excerpt FROM samples ORDER BY ts").fetchall()
    assert rows[0]["raw_excerpt"] is None
    assert rows[1]["raw_excerpt"] == "NEW"


def test_state_changes_and_sessions_kept_within_year() -> None:
    conn = init_db(":memory:")
    hid = _hid(conn)
    now = 365 * 86400
    record_state_change(conn, hid, ts=now - 100 * 86400, from_state=None, to_state="FREE")
    upsert_session(conn, hid, "u", None, "pts/0", login_ts=now - 200 * 86400, logout_ts=None)
    r = prune_old_data(conn, retention_days=90, raw_excerpt_keep_hours=24, now=now)
    assert r.deleted_state_changes == 0
    assert r.deleted_sessions == 0
