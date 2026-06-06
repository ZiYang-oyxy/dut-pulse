"""SqliteRepo: backend.db 的 async 包装。

设计:
* 内部持有一个 sqlite3.Connection (与原 db.py 单 conn 用法一致)。
* 所有 async 方法直接同步调 db.py 函数,不走 to_thread:SQLite 操作快,
  事件循环上同步执行的延迟可忽略,且与现有写串行化语义一致。
* DSN 形如 sqlite:///path 或 sqlite:///:memory:
"""

from __future__ import annotations

import sqlite3
from typing import Any

from backend import db
from backend.models import HostIn, HostOut, HostPatch, SampleIn, SampleRow


def _path_from_dsn(dsn: str) -> str:
    if not dsn.startswith("sqlite:///"):
        raise ValueError(f"not a sqlite DSN: {dsn!r}")
    rest = dsn[len("sqlite:///") :]
    return rest if rest else ":memory:"


class SqliteRepo:
    def __init__(self, dsn: str) -> None:
        self._dsn = dsn
        self._path = _path_from_dsn(dsn)
        self._conn: sqlite3.Connection | None = None

    @property
    def conn(self) -> sqlite3.Connection:
        if self._conn is None:
            raise RuntimeError("SqliteRepo not initialized; call await repo.init()")
        return self._conn

    async def init(self) -> None:
        if self._conn is None:
            self._conn = db.init_db(self._path)

    async def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    # ---------- hosts ----------
    async def add_host(self, host: HostIn, *, now: int | None = None) -> HostOut:
        return db.add_host(self.conn, host, now=now)

    async def get_host(self, host_id: int) -> HostOut | None:
        return db.get_host(self.conn, host_id)

    async def get_host_by_target(self, ssh_target: str) -> HostOut | None:
        return db.get_host_by_target(self.conn, ssh_target)

    async def list_hosts(self, *, enabled_only: bool = False) -> list[HostOut]:
        return db.list_hosts(self.conn, enabled_only=enabled_only)

    async def update_host(
        self, host_id: int, patch: HostPatch, *, now: int | None = None
    ) -> HostOut | None:
        return db.update_host(self.conn, host_id, patch, now=now)

    async def delete_host(self, host_id: int) -> bool:
        return db.delete_host(self.conn, host_id)

    # ---------- samples ----------
    async def insert_sample(self, host_id: int, s: SampleIn) -> int:
        return db.insert_sample(self.conn, host_id, s)

    async def latest_sample(self, host_id: int) -> SampleRow | None:
        return db.latest_sample(self.conn, host_id)

    # ---------- host_latest ----------
    async def upsert_host_latest(self, host_id: int, **fields: Any) -> None:
        db.upsert_host_latest(self.conn, host_id, **fields)

    async def get_host_latest_map(self, host_ids: list[int]) -> dict[int, dict[str, Any]]:
        rows = db.get_host_latest_map(self.conn, host_ids)
        return {hid: dict(r) for hid, r in rows.items()}

    # ---------- state changes ----------
    async def record_state_change(
        self,
        host_id: int,
        ts: int,
        from_state: str | None,
        to_state: str,
        who: str | None = None,
    ) -> int:
        return db.record_state_change(self.conn, host_id, ts, from_state, to_state, who)

    # ---------- sessions ----------
    async def upsert_session(
        self,
        host_id: int,
        user: str,
        from_ip: str | None,
        tty: str | None,
        login_ts: int,
        logout_ts: int | None,
    ) -> None:
        db.upsert_session(self.conn, host_id, user, from_ip, tty, login_ts, logout_ts)

    async def latest_login_ts(self, host_id: int) -> int | None:
        return db.latest_login_ts(self.conn, host_id)

    async def mark_open_sessions_closed(self, host_id: int, ts: int) -> int:
        return db.mark_open_sessions_closed(self.conn, host_id, ts)

    # ---------- boots ----------
    async def upsert_boot(self, host_id: int, boot_ts: int) -> None:
        db.upsert_boot(self.conn, host_id, boot_ts)

    # ---------- settings ----------
    async def get_all_settings(self) -> dict[str, Any]:
        return db.get_all_settings(self.conn)

    async def update_settings(self, patch: dict[str, Any]) -> dict[str, Any]:
        return db.update_settings(self.conn, patch)

    # ---------- prune ----------
    async def prune_old_data(self, **kw: Any) -> db.PruneResult:
        return db.prune_old_data(self.conn, **kw)
