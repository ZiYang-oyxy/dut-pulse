"""DB schema migration tests."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from backend.db import CURRENT_SCHEMA_VERSION, connect, init_db


def _tables(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    ).fetchall()
    return {r["name"] for r in rows}


def test_init_db_creates_all_tables() -> None:
    conn = init_db(":memory:")
    assert _tables(conn) >= {"hosts", "samples", "state_changes", "sessions", "settings"}
    assert conn.execute("PRAGMA user_version").fetchone()[0] == CURRENT_SCHEMA_VERSION


def test_init_db_is_idempotent(tmp_path: Path) -> None:
    db = tmp_path / "x.db"
    init_db(db).close()
    init_db(db).close()
    conn = connect(db)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == CURRENT_SCHEMA_VERSION


def test_wal_mode_on_file_db(tmp_path: Path) -> None:
    db = tmp_path / "x.db"
    conn = init_db(db)
    mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
    assert mode.lower() == "wal"


def test_samples_state_check_constraint() -> None:
    conn = init_db(":memory:")
    conn.execute(
        "INSERT INTO hosts(hostname, ssh_target, created_at, updated_at) "
        "VALUES('h', 'root@x', 1, 1)"
    )
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO samples(host_id, ts, reachable, state) VALUES(1, 1, 1, 'XXX')")


def test_foreign_key_cascade_on_host_delete() -> None:
    conn = init_db(":memory:")
    conn.execute(
        "INSERT INTO hosts(hostname, ssh_target, created_at, updated_at) "
        "VALUES('h', 'root@x', 1, 1)"
    )
    conn.execute("INSERT INTO samples(host_id, ts, reachable, state) VALUES(1, 1, 1, 'FREE')")
    conn.execute("DELETE FROM hosts WHERE id=1")
    assert conn.execute("SELECT COUNT(*) FROM samples").fetchone()[0] == 0


def _hosts_columns(conn: sqlite3.Connection) -> set[str]:
    return {r["name"] for r in conn.execute("PRAGMA table_info(hosts)").fetchall()}


def test_migrate_v2_to_v3_adds_jump_target(tmp_path: Path) -> None:
    db = tmp_path / "v2.db"
    # Build a v2 schema by hand (hosts table without jump_target).
    conn = connect(db)
    conn.executescript(
        """
        CREATE TABLE hosts (
          id          INTEGER PRIMARY KEY AUTOINCREMENT,
          hostname    TEXT NOT NULL,
          ssh_target  TEXT NOT NULL UNIQUE,
          lab         TEXT,
          team        TEXT,
          tags        TEXT,
          enabled     INTEGER NOT NULL DEFAULT 1,
          notes       TEXT,
          created_at  INTEGER NOT NULL,
          updated_at  INTEGER NOT NULL
        );
        CREATE TABLE samples (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          host_id INTEGER NOT NULL REFERENCES hosts(id) ON DELETE CASCADE,
          ts INTEGER NOT NULL,
          reachable INTEGER NOT NULL,
          state TEXT NOT NULL CHECK(state IN ('BUSY','OCCUPIED','IDLE_R','FREE','UNREACH')),
          reasons_json TEXT
        );
        CREATE TABLE state_changes (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          host_id INTEGER NOT NULL REFERENCES hosts(id) ON DELETE CASCADE,
          ts INTEGER NOT NULL, from_state TEXT, to_state TEXT NOT NULL, who TEXT
        );
        CREATE TABLE sessions (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          host_id INTEGER NOT NULL REFERENCES hosts(id) ON DELETE CASCADE,
          user TEXT NOT NULL, from_ip TEXT, tty TEXT,
          login_ts INTEGER NOT NULL, logout_ts INTEGER,
          UNIQUE(host_id, user, tty, login_ts)
        );
        CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        PRAGMA user_version = 2;
        """
    )
    conn.commit()
    assert "jump_target" not in _hosts_columns(conn)
    conn.close()

    # Now upgrade.
    conn = init_db(db)
    assert "jump_target" in _hosts_columns(conn)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == CURRENT_SCHEMA_VERSION


def test_migrate_v4_idempotent(tmp_path: Path) -> None:
    db = tmp_path / "x.db"
    init_db(db).close()
    init_db(db).close()
    conn = init_db(db)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == CURRENT_SCHEMA_VERSION
    assert "jump_target" in _hosts_columns(conn)


def test_fresh_init_has_jump_target() -> None:
    conn = init_db(":memory:")
    cols = _hosts_columns(conn)
    assert "jump_target" in cols
    assert "category" in cols and "group_name" in cols
    assert "lab" not in cols and "team" not in cols
