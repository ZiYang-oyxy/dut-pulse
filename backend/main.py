"""Production entry point.

Run via systemd:
    uvicorn backend.main:app --host 0.0.0.0 --port 28000

dev 不要走这个 —— 用 `backend.app:app`(不起 scheduler、不连 SSH)。
"""

from __future__ import annotations

import os
from pathlib import Path

from backend.app import create_app
from backend.db import init_db
from backend.ssh_runner import AsyncSshExecutor


def _build_app():  # type: ignore[no-untyped-def]
    db_path = os.environ.get("DUT_PULSE_DB", "/var/lib/dut-pulse/db.sqlite")

    # Ensure parent dir exists(systemd StateDirectory=dut-pulse 已创建,
    # 但本地手测时也要 work)。
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)

    # 首次启动 schema migration —— close 后让请求自己开新连接。
    init_db(db_path).close()

    # AsyncSshExecutor 在 plan-03 中没有 timeout/concurrency 构造参数 ——
    # 这两个值由 collector / scheduler 在 runtime 从 settings 表读取。
    executor = AsyncSshExecutor()
    return create_app(db_path, executor=executor)


app = _build_app()
