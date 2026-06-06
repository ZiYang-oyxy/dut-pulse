"""SQLite data access for DUT Pulse.

Conventions:
* All public functions take a `sqlite3.Connection` (or open one from `path`).
* Writes use `with conn:` for auto-commit-on-success / rollback-on-error.
* Connection is opened with `check_same_thread=False`; callers must serialize writes.
* Schema migrations bump `PRAGMA user_version`; only forward, no rollback.
"""

from __future__ import annotations

import json
import sqlite3
import time
from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from typing import Any, Final

from backend.models import HostIn, HostOut, HostPatch, SampleIn, SampleRow
from backend.settings_defaults import ALL_KEYS, DEFAULTS

CURRENT_SCHEMA_VERSION: Final[int] = 7


def _load_schema_sql() -> str:
    return (resources.files("backend") / "schema.sql").read_text(encoding="utf-8")


def connect(path: str | Path) -> sqlite3.Connection:
    """Open a SQLite connection with the project's standard PRAGMAs.

    `path=":memory:"` is supported (used in tests); WAL not applied there.
    """
    conn = sqlite3.connect(str(path), check_same_thread=False, isolation_level="DEFERRED")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    if str(path) != ":memory:":
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
    return conn


def init_db(path: str | Path) -> sqlite3.Connection:
    """Open `path`, run any pending migrations, return the connection."""
    conn = connect(path)
    _migrate(conn)
    return conn


def _migrate(conn: sqlite3.Connection) -> None:
    cur = conn.execute("PRAGMA user_version")
    version = int(cur.fetchone()[0])
    if version < 1:
        with conn:
            conn.executescript(_load_schema_sql())
            conn.execute(f"PRAGMA user_version = {1}")
            version = 1
    if version < 2:
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(samples)").fetchall()}
        with conn:
            if "reasons_json" not in cols:
                conn.execute("ALTER TABLE samples ADD COLUMN reasons_json TEXT")
            conn.execute("PRAGMA user_version = 2")
            version = 2
    if version < 3:
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(hosts)").fetchall()}
        with conn:
            if "jump_target" not in cols:
                conn.execute("ALTER TABLE hosts ADD COLUMN jump_target TEXT")
            conn.execute("PRAGMA user_version = 3")
            version = 3
    if version < 4:
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(hosts)").fetchall()}
        with conn:
            if "lab" in cols and "category" not in cols:
                conn.execute("ALTER TABLE hosts RENAME COLUMN lab TO category")
            if "team" in cols and "group_name" not in cols:
                conn.execute("ALTER TABLE hosts RENAME COLUMN team TO group_name")
            conn.execute("PRAGMA user_version = 4")
            version = 4
    if version < 5:
        with conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS boots (
                  id       INTEGER PRIMARY KEY AUTOINCREMENT,
                  host_id  INTEGER NOT NULL REFERENCES hosts(id) ON DELETE CASCADE,
                  boot_ts  INTEGER NOT NULL,
                  UNIQUE(host_id, boot_ts)
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_boots_host_ts ON boots(host_id, boot_ts DESC)"
            )
            conn.execute("PRAGMA user_version = 5")
            version = 5
    if version < 6:
        with conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS host_latest (
                  host_id       INTEGER PRIMARY KEY REFERENCES hosts(id) ON DELETE CASCADE,
                  ts            INTEGER NOT NULL,
                  state         TEXT NOT NULL,
                  reachable     INTEGER NOT NULL,
                  load_5m       REAL,
                  nproc         INTEGER,
                  load_ratio    REAL,
                  disk_root_pct INTEGER,
                  mem_used_pct  REAL,
                  active_users  INTEGER,
                  min_idle_sec  INTEGER,
                  top_user      TEXT,
                  top_user_from TEXT
                )
                """
            )
            conn.execute("PRAGMA user_version = 6")
            version = 6
    if version < 7:
        with conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS heatmap_buckets (
                  host_id      INTEGER NOT NULL REFERENCES hosts(id) ON DELETE CASCADE,
                  window_kind  TEXT NOT NULL,
                  bucket_start INTEGER NOT NULL,
                  state        TEXT NOT NULL,
                  PRIMARY KEY (host_id, window_kind, bucket_start)
                );
                CREATE INDEX IF NOT EXISTS idx_heatmap_buckets_window
                  ON heatmap_buckets(window_kind, bucket_start);
                """
            )
            conn.execute("PRAGMA user_version = 7")
            version = 7
    if version > CURRENT_SCHEMA_VERSION:
        raise RuntimeError(
            f"DB schema version {version} > expected {CURRENT_SCHEMA_VERSION}; "
            "downgrade not supported"
        )


def get_all_settings(conn: sqlite3.Connection) -> dict[str, Any]:
    """Return all settings, falling back to DEFAULTS for missing keys."""
    rows = conn.execute("SELECT key, value FROM settings").fetchall()
    stored = {r["key"]: json.loads(r["value"]) for r in rows}
    out: dict[str, Any] = {}
    for k, default in DEFAULTS.items():
        out[k] = stored[k] if k in stored else default
    return out


def get_setting(conn: sqlite3.Connection, key: str) -> Any:
    if key not in ALL_KEYS:
        raise ValueError(f"unknown settings key: {key}")
    row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    if row is None:
        return DEFAULTS[key]
    return json.loads(row["value"])


def update_settings(conn: sqlite3.Connection, patch: dict[str, Any]) -> dict[str, Any]:
    """Upsert each key/value. Unknown keys raise ValueError."""
    bad = set(patch) - ALL_KEYS
    if bad:
        raise ValueError(f"unknown settings keys: {sorted(bad)}")
    with conn:
        for k, v in patch.items():
            conn.execute(
                "INSERT INTO settings(key, value) VALUES(?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (k, json.dumps(v)),
            )
    return get_all_settings(conn)


def _row_to_host(row: sqlite3.Row) -> HostOut:
    return HostOut(
        id=row["id"],
        hostname=row["hostname"],
        ssh_target=row["ssh_target"],
        jump_target=row["jump_target"],
        category=row["category"],
        group_name=row["group_name"],
        tags=json.loads(row["tags"]) if row["tags"] else [],
        enabled=bool(row["enabled"]),
        notes=row["notes"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def add_host(conn: sqlite3.Connection, host: HostIn, *, now: int | None = None) -> HostOut:
    ts = int(now if now is not None else time.time())
    with conn:
        cur = conn.execute(
            "INSERT INTO hosts(hostname, ssh_target, jump_target, category, group_name, tags, "
            "enabled, notes, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (
                host.hostname,
                host.ssh_target,
                host.jump_target,
                host.category,
                host.group_name,
                json.dumps(host.tags),
                int(host.enabled),
                host.notes,
                ts,
                ts,
            ),
        )
        host_id = cur.lastrowid
    row = conn.execute("SELECT * FROM hosts WHERE id=?", (host_id,)).fetchone()
    return _row_to_host(row)


def get_host(conn: sqlite3.Connection, host_id: int) -> HostOut | None:
    row = conn.execute("SELECT * FROM hosts WHERE id=?", (host_id,)).fetchone()
    return _row_to_host(row) if row else None


def get_host_by_target(conn: sqlite3.Connection, ssh_target: str) -> HostOut | None:
    row = conn.execute("SELECT * FROM hosts WHERE ssh_target=?", (ssh_target,)).fetchone()
    return _row_to_host(row) if row else None


def list_hosts(conn: sqlite3.Connection, *, enabled_only: bool = False) -> list[HostOut]:
    sql = "SELECT * FROM hosts"
    if enabled_only:
        sql += " WHERE enabled=1"
    sql += " ORDER BY hostname"
    rows = conn.execute(sql).fetchall()
    return [_row_to_host(r) for r in rows]


def update_host(
    conn: sqlite3.Connection, host_id: int, patch: HostPatch, *, now: int | None = None
) -> HostOut | None:
    fields = patch.model_dump(exclude_unset=True)
    if not fields:
        return get_host(conn, host_id)
    columns: list[str] = []
    values: list[Any] = []
    for k, v in fields.items():
        if k == "tags":
            columns.append("tags=?")
            values.append(json.dumps(v))
        elif k == "enabled":
            columns.append("enabled=?")
            values.append(int(v))
        else:
            columns.append(f"{k}=?")
            values.append(v)
    columns.append("updated_at=?")
    values.append(int(now if now is not None else time.time()))
    values.append(host_id)
    with conn:
        conn.execute(f"UPDATE hosts SET {', '.join(columns)} WHERE id=?", values)
    return get_host(conn, host_id)


def delete_host(conn: sqlite3.Connection, host_id: int) -> bool:
    with conn:
        cur = conn.execute("DELETE FROM hosts WHERE id=?", (host_id,))
        return cur.rowcount > 0


def insert_sample(
    conn: sqlite3.Connection, host_id: int, s: SampleIn, *, commit: bool = True
) -> int:
    cur = conn.execute(
        """
        INSERT INTO samples(
          host_id, ts, reachable, state, load_5m, nproc, load_ratio,
          cpu_idle_pct, mem_used_pct, disk_root_pct, active_users, min_idle_sec,
          top_user, top_user_from, raw_excerpt, error, reasons_json
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        (
            host_id,
            s.ts,
            int(s.reachable),
            s.state,
            s.load_5m,
            s.nproc,
            s.load_ratio,
            s.cpu_idle_pct,
            s.mem_used_pct,
            s.disk_root_pct,
            s.active_users,
            s.min_idle_sec,
            s.top_user,
            s.top_user_from,
            s.raw_excerpt,
            s.error,
            json.dumps(s.reasons) if s.reasons else None,
        ),
    )
    if commit:
        conn.commit()
    return int(cur.lastrowid or 0)


def _row_to_sample(row: sqlite3.Row) -> SampleRow:
    data = dict(row)
    raw = data.pop("reasons_json", None)
    data["reasons"] = json.loads(raw) if raw else []
    return SampleRow(**data)


def upsert_host_latest(
    conn: sqlite3.Connection,
    host_id: int,
    *,
    ts: int,
    state: str,
    reachable: bool,
    load_5m: float | None,
    nproc: int | None,
    load_ratio: float | None,
    disk_root_pct: int | None,
    mem_used_pct: float | None,
    active_users: int | None,
    min_idle_sec: int | None,
    top_user: str | None,
    top_user_from: str | None,
    commit: bool = True,
) -> None:
    conn.execute(
        """
        INSERT INTO host_latest(
          host_id, ts, state, reachable, load_5m, nproc, load_ratio,
          disk_root_pct, mem_used_pct, active_users, min_idle_sec,
          top_user, top_user_from
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(host_id) DO UPDATE SET
          ts=excluded.ts,
          state=excluded.state,
          reachable=excluded.reachable,
          load_5m=excluded.load_5m,
          nproc=excluded.nproc,
          load_ratio=excluded.load_ratio,
          disk_root_pct=excluded.disk_root_pct,
          mem_used_pct=excluded.mem_used_pct,
          active_users=excluded.active_users,
          min_idle_sec=excluded.min_idle_sec,
          top_user=excluded.top_user,
          top_user_from=excluded.top_user_from
        """,
        (
            host_id,
            ts,
            state,
            int(reachable),
            load_5m,
            nproc,
            load_ratio,
            disk_root_pct,
            mem_used_pct,
            active_users,
            min_idle_sec,
            top_user,
            top_user_from,
        ),
    )
    if commit:
        conn.commit()


def get_host_latest_map(
    conn: sqlite3.Connection, host_ids: list[int]
) -> dict[int, sqlite3.Row]:
    if not host_ids:
        return {}
    placeholders = ",".join("?" for _ in host_ids)
    rows = conn.execute(
        f"SELECT * FROM host_latest WHERE host_id IN ({placeholders})", list(host_ids)
    ).fetchall()
    return {r["host_id"]: r for r in rows}


def latest_sample(conn: sqlite3.Connection, host_id: int) -> SampleRow | None:
    row = conn.execute(
        "SELECT * FROM samples WHERE host_id=? ORDER BY ts DESC LIMIT 1",
        (host_id,),
    ).fetchone()
    if row is None:
        return None
    return _row_to_sample(row)


def record_state_change(
    conn: sqlite3.Connection,
    host_id: int,
    ts: int,
    from_state: str | None,
    to_state: str,
    who: str | None = None,
    *,
    commit: bool = True,
) -> int:
    cur = conn.execute(
        "INSERT INTO state_changes(host_id, ts, from_state, to_state, who) VALUES(?,?,?,?,?)",
        (host_id, ts, from_state, to_state, who),
    )
    if commit:
        conn.commit()
    return int(cur.lastrowid or 0)


def list_state_changes(
    conn: sqlite3.Connection,
    host_id: int,
    *,
    since: int | None = None,
    limit: int = 1000,
) -> list[sqlite3.Row]:
    sql = "SELECT * FROM state_changes WHERE host_id=?"
    args: list[Any] = [host_id]
    if since is not None:
        sql += " AND ts >= ?"
        args.append(since)
    sql += " ORDER BY ts DESC LIMIT ?"
    args.append(limit)
    return conn.execute(sql, args).fetchall()


def upsert_session(
    conn: sqlite3.Connection,
    host_id: int,
    user: str,
    from_ip: str | None,
    tty: str | None,
    login_ts: int,
    logout_ts: int | None,
    *,
    commit: bool = True,
) -> None:
    conn.execute(
        """
        INSERT INTO sessions(host_id, user, from_ip, tty, login_ts, logout_ts)
        VALUES(?,?,?,?,?,?)
        ON CONFLICT(host_id, user, tty, login_ts)
        DO UPDATE SET
          logout_ts = COALESCE(excluded.logout_ts, sessions.logout_ts),
          from_ip   = COALESCE(excluded.from_ip,   sessions.from_ip)
        """,
        (host_id, user, from_ip, tty, login_ts, logout_ts),
    )
    if commit:
        conn.commit()


def upsert_boot(
    conn: sqlite3.Connection, host_id: int, boot_ts: int, *, commit: bool = True
) -> None:
    conn.execute(
        "INSERT INTO boots(host_id, boot_ts) VALUES(?, ?) "
        "ON CONFLICT(host_id, boot_ts) DO NOTHING",
        (host_id, boot_ts),
    )
    if commit:
        conn.commit()


def latest_login_ts(conn: sqlite3.Connection, host_id: int) -> int | None:
    row = conn.execute(
        "SELECT MAX(login_ts) AS m FROM sessions WHERE host_id=?", (host_id,)
    ).fetchone()
    return row["m"] if row and row["m"] is not None else None


def mark_open_sessions_closed(conn: sqlite3.Connection, host_id: int, ts: int) -> int:
    with conn:
        cur = conn.execute(
            "UPDATE sessions SET logout_ts=? WHERE host_id=? AND logout_ts IS NULL "
            "AND login_ts <= ?",
            (ts, host_id, ts),
        )
        return cur.rowcount


def recent_sessions(
    conn: sqlite3.Connection, host_id: int, *, limit: int = 10
) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM sessions WHERE host_id=? ORDER BY login_ts DESC LIMIT ?",
        (host_id, limit),
    ).fetchall()


@dataclass(slots=True)
class PruneResult:
    deleted_samples: int
    stripped_raw: int
    deleted_state_changes: int
    deleted_sessions: int
    deleted_boots: int = 0


def prune_old_data(
    conn: sqlite3.Connection,
    *,
    retention_days: int,
    raw_excerpt_keep_hours: int,
    state_changes_keep_days: int = 365,
    sessions_keep_days: int = 365,
    boots_keep_days: int = 365,
    now: int | None = None,
) -> PruneResult:
    t = int(now if now is not None else time.time())
    samples_cutoff = t - retention_days * 86400
    raw_cutoff = t - raw_excerpt_keep_hours * 3600
    sc_cutoff = t - state_changes_keep_days * 86400
    sess_cutoff = t - sessions_keep_days * 86400
    boots_cutoff = t - boots_keep_days * 86400

    with conn:
        c1 = conn.execute("DELETE FROM samples WHERE ts < ?", (samples_cutoff,))
        c2 = conn.execute(
            "UPDATE samples SET raw_excerpt = NULL WHERE raw_excerpt IS NOT NULL AND ts < ?",
            (raw_cutoff,),
        )
        c3 = conn.execute("DELETE FROM state_changes WHERE ts < ?", (sc_cutoff,))
        c4 = conn.execute(
            "DELETE FROM sessions WHERE COALESCE(logout_ts, login_ts) < ?",
            (sess_cutoff,),
        )
        c5 = conn.execute("DELETE FROM boots WHERE boot_ts < ?", (boots_cutoff,))

    return PruneResult(
        deleted_samples=c1.rowcount,
        stripped_raw=c2.rowcount,
        deleted_state_changes=c3.rowcount,
        deleted_sessions=c4.rowcount,
        deleted_boots=c5.rowcount,
    )
