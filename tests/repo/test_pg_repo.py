"""PgRepo 端到端验证 —— 需 DUT_PULSE_TEST_DSN 指向可写 PG (TimescaleDB)。

环境变量未设置时全部 skip;CI/dev 在配好 PG 时再开启。

每次跑前清空表 (TRUNCATE ... CASCADE),保证幂等。
"""

from __future__ import annotations

import os

import pytest

from backend.repo import make_repo
from backend.repo.pg_repo import PgRepo
from tests.repo._shared import assert_repo_roundtrip

PG_DSN = os.environ.get("DUT_PULSE_TEST_DSN", "")
pytestmark = pytest.mark.skipif(not PG_DSN, reason="DUT_PULSE_TEST_DSN unset")


async def _truncate_all(repo: PgRepo) -> None:
    async with repo.pool.acquire() as c:
        # CASCADE 把外键依赖的表一起清。samples 是 hypertable,可以 TRUNCATE。
        await c.execute(
            "TRUNCATE hosts, samples, host_latest, state_changes, sessions, boots, "
            "heatmap_buckets, settings RESTART IDENTITY CASCADE"
        )


async def test_make_repo_returns_pg() -> None:
    repo = make_repo(PG_DSN)
    assert isinstance(repo, PgRepo)
    await repo.init()
    await repo.close()


async def test_pg_repo_full_roundtrip() -> None:
    repo = make_repo(PG_DSN)
    await repo.init()
    try:
        await _truncate_all(repo)
        await assert_repo_roundtrip(repo)
    finally:
        await _truncate_all(repo)
        await repo.close()
