"""host_latest projection: upsert + read-by-host-ids map."""

from __future__ import annotations

from pathlib import Path

from backend.db import add_host, get_host_latest_map, init_db, upsert_host_latest
from backend.models import HostIn


def test_upsert_inserts_and_overwrites(tmp_path: Path) -> None:
    conn = init_db(tmp_path / "db.sqlite")
    h = add_host(conn, HostIn(hostname="h", ssh_target="root@h"))

    upsert_host_latest(
        conn,
        h.id,
        ts=1000,
        state="FREE",
        reachable=True,
        load_5m=0.1,
        nproc=8,
        load_ratio=0.01,
        disk_root_pct=50,
        mem_used_pct=10.0,
        active_users=0,
        min_idle_sec=None,
        top_user=None,
        top_user_from=None,
    )
    m = get_host_latest_map(conn, [h.id])
    assert m[h.id]["state"] == "FREE"
    assert m[h.id]["ts"] == 1000
    assert m[h.id]["reachable"] == 1

    # Second upsert overwrites the row (PK on host_id).
    upsert_host_latest(
        conn,
        h.id,
        ts=1060,
        state="BUSY",
        reachable=True,
        load_5m=9.0,
        nproc=8,
        load_ratio=1.1,
        disk_root_pct=50,
        mem_used_pct=20.0,
        active_users=1,
        min_idle_sec=10,
        top_user="alice",
        top_user_from="1.2.3.4",
    )
    m = get_host_latest_map(conn, [h.id])
    assert m[h.id]["state"] == "BUSY"
    assert m[h.id]["ts"] == 1060
    assert m[h.id]["top_user"] == "alice"
    assert m[h.id]["min_idle_sec"] == 10

    # Only one row per host (PK).
    cnt = conn.execute("SELECT COUNT(*) FROM host_latest").fetchone()[0]
    assert cnt == 1


def test_get_host_latest_map_empty_input(tmp_path: Path) -> None:
    conn = init_db(tmp_path / "db.sqlite")
    assert get_host_latest_map(conn, []) == {}


def test_get_host_latest_map_filters_to_requested_ids(tmp_path: Path) -> None:
    conn = init_db(tmp_path / "db.sqlite")
    h1 = add_host(conn, HostIn(hostname="h1", ssh_target="root@h1"))
    h2 = add_host(conn, HostIn(hostname="h2", ssh_target="root@h2"))
    for h in (h1, h2):
        upsert_host_latest(
            conn,
            h.id,
            ts=1000,
            state="FREE",
            reachable=True,
            load_5m=0.0,
            nproc=8,
            load_ratio=0.0,
            disk_root_pct=10,
            mem_used_pct=5.0,
            active_users=0,
            min_idle_sec=None,
            top_user=None,
            top_user_from=None,
        )
    m = get_host_latest_map(conn, [h1.id])
    assert set(m) == {h1.id}


def test_migrate_v5_to_v6_preserves_data(tmp_path: Path) -> None:
    """Old DB at v5 upgrades to v6 with empty host_latest table."""
    from backend.db import connect

    db = tmp_path / "v5.db"
    # Build a v5 db by running init_db then forcing user_version back (simulating older code).
    conn = init_db(db)
    h = add_host(conn, HostIn(hostname="h", ssh_target="root@h"))
    # Insert some samples; they must survive migration.
    conn.execute(
        "INSERT INTO samples(host_id, ts, reachable, state) VALUES(?, ?, 1, 'FREE')",
        (h.id, 100),
    )
    conn.commit()
    # Drop host_latest if it exists, force version back to 5.
    conn.execute("DROP TABLE IF EXISTS host_latest")
    conn.execute("PRAGMA user_version = 5")
    conn.commit()
    conn.close()

    conn2 = init_db(db)
    assert conn2.execute("PRAGMA user_version").fetchone()[0] >= 6
    # Data preserved
    n_hosts = conn2.execute("SELECT COUNT(*) FROM hosts").fetchone()[0]
    n_samples = conn2.execute("SELECT COUNT(*) FROM samples").fetchone()[0]
    assert n_hosts == 1 and n_samples == 1
    # host_latest exists, empty
    n_proj = conn2.execute("SELECT COUNT(*) FROM host_latest").fetchone()[0]
    assert n_proj == 0
    # Sanity: connect again is a no-op (idempotent).
    conn2.close()
    init_db(db).close()


def test_upsert_cascade_on_host_delete(tmp_path: Path) -> None:
    conn = init_db(tmp_path / "db.sqlite")
    h = add_host(conn, HostIn(hostname="h", ssh_target="root@h"))
    upsert_host_latest(
        conn,
        h.id,
        ts=1,
        state="FREE",
        reachable=True,
        load_5m=0.0,
        nproc=1,
        load_ratio=0.0,
        disk_root_pct=0,
        mem_used_pct=0.0,
        active_users=0,
        min_idle_sec=None,
        top_user=None,
        top_user_from=None,
    )
    conn.execute("DELETE FROM hosts WHERE id=?", (h.id,))
    conn.commit()
    assert get_host_latest_map(conn, [h.id]) == {}
