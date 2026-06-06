"""Test seed helpers — populate a tmp DB for API integration tests.

Kept separate from conftest.py so plan-06 smoke scripts can import it directly.
"""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path

from backend.db import (
    add_host,
    init_db,
    insert_sample,
    record_state_change,
    upsert_host_latest,
    upsert_session,
)
from backend.models import HostIn, SampleIn


def open_db(path: str | Path) -> sqlite3.Connection:
    """init + connect in one shot, fixture-friendly."""
    return init_db(path)


def seed_host(
    conn: sqlite3.Connection,
    *,
    hostname: str = "h1",
    ssh_target: str = "root@1.1.1.1",
    jump_target: str | None = None,
    category: str | None = "cat1",
    group_name: str | None = "grp1",
    tags: list[str] | None = None,
    enabled: bool = True,
    notes: str | None = None,
) -> int:
    h = add_host(
        conn,
        HostIn(
            hostname=hostname,
            ssh_target=ssh_target,
            jump_target=jump_target,
            category=category,
            group_name=group_name,
            tags=tags or [],
            enabled=enabled,
            notes=notes,
        ),
    )
    return h.id


def seed_sample(
    conn: sqlite3.Connection,
    host_id: int,
    ts: int,
    state: str = "FREE",
    *,
    reachable: bool = True,
    load_5m: float | None = 0.1,
    nproc: int | None = 8,
    load_ratio: float | None = 0.0125,
    cpu_idle_pct: float | None = 99.0,
    mem_used_pct: float | None = 5.0,
    disk_root_pct: int | None = 10,
    active_users: int | None = 0,
    min_idle_sec: int | None = None,
    top_user: str | None = None,
    top_user_from: str | None = None,
    raw_excerpt: str | None = None,
    error: str | None = None,
) -> int:
    s = SampleIn(
        ts=ts,
        reachable=reachable,
        load_5m=load_5m,
        nproc=nproc,
        load_ratio=load_ratio,
        cpu_idle_pct=cpu_idle_pct,
        mem_used_pct=mem_used_pct,
        disk_root_pct=disk_root_pct,
        active_users=active_users,
        min_idle_sec=min_idle_sec,
        top_user=top_user,
        top_user_from=top_user_from,
        raw_excerpt=raw_excerpt,
        state=state,  # type: ignore[arg-type]
        error=error,
    )
    sid = insert_sample(conn, host_id, s)
    # Mirror collector behavior: keep host_latest projection in sync with the
    # newest sample so summary/list endpoints (which read the projection) see
    # this seeded state.
    upsert_host_latest(
        conn,
        host_id,
        ts=ts,
        state=state,
        reachable=reachable,
        load_5m=load_5m,
        nproc=nproc,
        load_ratio=load_ratio,
        disk_root_pct=disk_root_pct,
        mem_used_pct=mem_used_pct,
        active_users=active_users,
        min_idle_sec=min_idle_sec,
        top_user=top_user,
        top_user_from=top_user_from,
    )
    return sid


def seed_state_change(
    conn: sqlite3.Connection,
    host_id: int,
    ts: int,
    from_state: str | None,
    to_state: str,
    who: str | None = None,
) -> None:
    record_state_change(conn, host_id, ts, from_state, to_state, who)


def seed_session(
    conn: sqlite3.Connection,
    host_id: int,
    *,
    user: str = "alice",
    from_ip: str | None = "192.0.2.1",
    tty: str | None = "pts/0",
    login_ts: int,
    logout_ts: int | None = None,
) -> None:
    upsert_session(conn, host_id, user, from_ip, tty, login_ts, logout_ts)


def now_floor_minute() -> int:
    return int(time.time()) // 60 * 60
