"""DB v3 → v4 migration: lab/team → category/group_name."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from backend.db import CURRENT_SCHEMA_VERSION, connect, init_db


def _hosts_columns(conn: sqlite3.Connection) -> set[str]:
    return {r["name"] for r in conn.execute("PRAGMA table_info(hosts)").fetchall()}


def _build_v3(db: Path) -> None:
    """Hand-build a v3 schema (with lab/team and jump_target)."""
    conn = connect(db)
    conn.executescript(
        """
        CREATE TABLE hosts (
          id          INTEGER PRIMARY KEY AUTOINCREMENT,
          hostname    TEXT NOT NULL,
          ssh_target  TEXT NOT NULL UNIQUE,
          jump_target TEXT,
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
        PRAGMA user_version = 3;
        """
    )
    conn.commit()
    conn.close()


def test_migrate_v3_to_v4_renames_columns(tmp_path: Path) -> None:
    db = tmp_path / "v3.db"
    _build_v3(db)

    conn = connect(db)
    conn.execute(
        "INSERT INTO hosts(hostname, ssh_target, lab, team, tags, created_at, updated_at) "
        "VALUES('h1', 'root@1.1.1.1', 'labA', 'teamB', '[\"a\"]', 100, 100)"
    )
    conn.commit()
    cols_before = _hosts_columns(conn)
    assert "lab" in cols_before and "team" in cols_before
    assert "category" not in cols_before and "group_name" not in cols_before
    conn.close()

    conn = init_db(db)
    cols_after = _hosts_columns(conn)
    assert "category" in cols_after and "group_name" in cols_after
    assert "lab" not in cols_after and "team" not in cols_after
    assert conn.execute("PRAGMA user_version").fetchone()[0] == CURRENT_SCHEMA_VERSION

    row = conn.execute("SELECT category, group_name, tags FROM hosts WHERE id=1").fetchone()
    assert row["category"] == "labA"
    assert row["group_name"] == "teamB"
    assert row["tags"] == '["a"]'


def test_migrate_v3_to_v4_idempotent(tmp_path: Path) -> None:
    db = tmp_path / "v4.db"
    init_db(db).close()
    init_db(db).close()
    conn = init_db(db)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == CURRENT_SCHEMA_VERSION
    cols = _hosts_columns(conn)
    assert "category" in cols and "group_name" in cols
