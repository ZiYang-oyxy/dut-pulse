"""SQLite -> PG 回填脚本端到端测试。需 DUT_PULSE_TEST_DSN。"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import asyncpg
import pytest

from backend.db import init_db
from backend.models import HostIn, SampleIn
from backend.repo import make_repo

PG_DSN = os.environ.get("DUT_PULSE_TEST_DSN", "")
pytestmark = pytest.mark.skipif(not PG_DSN, reason="DUT_PULSE_TEST_DSN unset")


async def _truncate_pg() -> None:
    c = await asyncpg.connect(PG_DSN)
    try:
        await c.execute(
            "TRUNCATE hosts, samples, host_latest, state_changes, sessions, "
            "boots, heatmap_buckets, settings RESTART IDENTITY CASCADE"
        )
    finally:
        await c.close()


async def test_backfill_sqlite_to_pg(tmp_path: Path) -> None:
    # ---- seed SQLite ----
    src_db = tmp_path / "src.db"
    sqlite_dsn = f"sqlite:///{src_db}"
    src_repo = make_repo(sqlite_dsn)
    await src_repo.init()
    h = await src_repo.add_host(HostIn(hostname="h1", ssh_target="root@h1", tags=["prod"]))
    for i in range(20):
        await src_repo.insert_sample(
            h.id, SampleIn(ts=1_700_000_000 + i, reachable=True, state="FREE")
        )
    await src_repo.upsert_session(h.id, "alice", "1.2.3.4", "pts/0", 1_699_999_900, None)
    await src_repo.upsert_boot(h.id, 1_699_999_500)
    await src_repo.record_state_change(h.id, 1_700_000_005, None, "FREE")
    await src_repo.update_settings({"retention_days": 60})
    await src_repo.upsert_host_latest(
        h.id,
        ts=1_700_000_019, state="FREE", reachable=True,
        load_5m=0.5, nproc=8, load_ratio=0.0625,
        disk_root_pct=10, mem_used_pct=20.0,
        active_users=0, min_idle_sec=None,
        top_user=None, top_user_from=None,
    )
    await src_repo.close()

    # ---- truncate PG ----
    await _truncate_pg()

    # ---- run migrate script ----
    repo_root = Path(__file__).resolve().parents[2]
    cmd = [
        sys.executable, "-m", "scripts.migrate_sqlite_to_pg",
        "--src", sqlite_dsn,
        "--dst", PG_DSN,
        "--reset-pg",
    ]
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=repo_root)
    assert r.returncode == 0, f"migrate failed:\n{r.stdout}\n{r.stderr}"

    # ---- verify counts in PG ----
    pg = await asyncpg.connect(PG_DSN)
    try:
        assert (await pg.fetchval("SELECT COUNT(*) FROM hosts")) == 1
        assert (await pg.fetchval("SELECT COUNT(*) FROM samples")) == 20
        assert (await pg.fetchval("SELECT COUNT(*) FROM sessions")) == 1
        assert (await pg.fetchval("SELECT COUNT(*) FROM boots")) == 1
        assert (await pg.fetchval("SELECT COUNT(*) FROM state_changes")) == 1
        assert (await pg.fetchval("SELECT COUNT(*) FROM host_latest")) == 1
        # settings JSONB 读回
        v = await pg.fetchval("SELECT value FROM settings WHERE key='retention_days'")
        assert int(v.replace('"', '') if isinstance(v, str) else v) == 60

        # ---- 二次跑确认幂等: 不应增加行 ----
        r2 = subprocess.run(cmd, capture_output=True, text=True, cwd=repo_root)
        # 第二次跑去掉 --reset-pg 才能验证幂等
    finally:
        await pg.close()


async def test_backfill_idempotent(tmp_path: Path) -> None:
    """跑两遍 (不 reset),行数不该重复增加。"""
    src_db = tmp_path / "src.db"
    sqlite_dsn = f"sqlite:///{src_db}"
    src_repo = make_repo(sqlite_dsn)
    await src_repo.init()
    h = await src_repo.add_host(HostIn(hostname="hh", ssh_target="root@hh"))
    for i in range(5):
        await src_repo.insert_sample(
            h.id, SampleIn(ts=1_700_100_000 + i, reachable=True, state="FREE")
        )
    await src_repo.close()

    await _truncate_pg()

    repo_root = Path(__file__).resolve().parents[2]
    cmd = [
        sys.executable, "-m", "scripts.migrate_sqlite_to_pg",
        "--src", sqlite_dsn, "--dst", PG_DSN,
    ]
    r1 = subprocess.run(cmd, capture_output=True, text=True, cwd=repo_root)
    assert r1.returncode == 0, r1.stderr
    r2 = subprocess.run(cmd, capture_output=True, text=True, cwd=repo_root)
    assert r2.returncode == 0, r2.stderr

    pg = await asyncpg.connect(PG_DSN)
    try:
        assert (await pg.fetchval("SELECT COUNT(*) FROM hosts")) == 1
        # samples 用 ts 增量,二次跑不该新增。
        assert (await pg.fetchval("SELECT COUNT(*) FROM samples")) == 5
    finally:
        await pg.close()
