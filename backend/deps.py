"""FastAPI dependency factories.

设计原则:
* 不做模块级全局 —— 资源(db_path / scheduler)挂在 `app.state` 上,
  方便测试用 `create_app(db_path=tmp, executor=Fake())` 整体注入。
* `get_conn` 是 generator dep:每个请求 open/close 一次。SQLite 在 WAL
  模式下并发读不互锁,这种用法对 ~50 host 的小流量没问题。
* `get_scheduler` 仅在 lifespan 完成后可用,否则 503 —— 防止 sample-now
  在启动竞争窗口被调用。
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from typing import Any

from fastapi import Depends, HTTPException, Request

from backend.db import connect, get_all_settings


def get_conn(request: Request) -> Iterator[sqlite3.Connection]:
    db_path = getattr(request.app.state, "db_path", None)
    if db_path is None:
        raise HTTPException(status_code=503, detail="db not initialized")
    conn = connect(db_path)
    try:
        yield conn
    finally:
        conn.close()


def get_scheduler(request: Request):  # type: ignore[no-untyped-def]
    sched = getattr(request.app.state, "scheduler", None)
    if sched is None:
        raise HTTPException(status_code=503, detail="scheduler not started")
    return sched


def get_db_settings(
    conn: sqlite3.Connection = Depends(get_conn),  # noqa: B008
) -> dict[str, Any]:
    return get_all_settings(conn)
