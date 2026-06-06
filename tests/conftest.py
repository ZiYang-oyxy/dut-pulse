"""Shared pytest fixtures —— PG-only via testcontainers。

session 级 timescaledb 容器只启动一次,每个测试通过 `pg_repo` fixture 拿到一个
TRUNCATE 干净状态的 PgRepo;app fixture 在其上挂 FastAPI。

如果 docker / testcontainers 不可用,所有需要 PG 的测试自动 skip,纯函数测试不受影响。
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator, Iterator

import pytest
import pytest_asyncio


@pytest.fixture(scope="session")
def pg_dsn() -> Iterator[str]:
    """启动 timescaledb 容器(session 级),返回 DSN。

    优先级:
    1) 环境变量 DUT_PULSE_TEST_DSN(CI/外部 PG 直连)
    2) testcontainers 拉一个 timescale/timescaledb:latest-pg16 容器
    3) 都不行 → skip 整组依赖 PG 的测试
    """
    env_dsn = os.environ.get("DUT_PULSE_TEST_DSN", "").strip()
    if env_dsn:
        yield env_dsn
        return

    try:
        from testcontainers.postgres import PostgresContainer
    except ImportError:
        pytest.skip("testcontainers not installed; set DUT_PULSE_TEST_DSN to skip")
        return

    try:
        ctr = PostgresContainer(
            "timescale/timescaledb:latest-pg16",
            username="dutpulse",
            password="dutpulse",
            dbname="dutpulse",
        )
        ctr.start()
    except Exception as e:  # noqa: BLE001 — docker 缺失 / 镜像拉不动等
        pytest.skip(f"failed to start timescaledb container: {e}")
        return

    try:
        # testcontainers 默认给的 url 是 sqlalchemy 风格 postgresql+psycopg2://
        # 我们要 asyncpg 接受的形式,自己拼。
        host = ctr.get_container_host_ip()
        port = ctr.get_exposed_port(5432)
        dsn = f"postgres://dutpulse:dutpulse@{host}:{port}/dutpulse"
        yield dsn
    finally:
        try:
            ctr.stop()
        except Exception:  # noqa: BLE001
            pass


@pytest_asyncio.fixture()
async def pg_repo(pg_dsn: str):  # type: ignore[no-untyped-def]
    """单测级 PgRepo:每个测试前 TRUNCATE 一次;返回的 repo 已 init 完毕。"""
    from backend.repo import make_repo
    from backend.repo.repo import PgRepo

    repo = make_repo(pg_dsn)
    await repo.init()
    assert isinstance(repo, PgRepo)
    try:
        async with repo.pool.acquire() as c:
            await c.execute(
                "TRUNCATE hosts, samples, host_latest, state_changes, sessions, "
                "boots, settings RESTART IDENTITY CASCADE"
            )
        yield repo
    finally:
        await repo.close()


@pytest_asyncio.fixture()
async def app_client(pg_dsn: str):  # type: ignore[no-untyped-def]
    """yield (httpx.AsyncClient, FastAPI app);scheduler 关闭(DUT_PULSE_SCHED=0)。

    测试前 TRUNCATE。
    """
    from httpx import ASGITransport, AsyncClient

    from backend.app import create_app
    from backend.repo import make_repo

    # 清表
    repo = make_repo(pg_dsn)
    await repo.init()
    try:
        async with repo.pool.acquire() as c:
            await c.execute(
                "TRUNCATE hosts, samples, host_latest, state_changes, sessions, "
                "boots, settings RESTART IDENTITY CASCADE"
            )
    finally:
        await repo.close()

    os.environ["DUT_PULSE_SCHED"] = "0"
    app = create_app(pg_dsn)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        async with app.router.lifespan_context(app):
            yield client, app


@pytest_asyncio.fixture()
async def app_no_dsn() -> AsyncIterator:  # type: ignore[no-untyped-def]
    """yield 一个无 DSN 启动的 app(健康检查应返回 503)。"""
    # 重新加载 backend.app 模块以触发 _DSN 为空的分支
    import importlib

    from httpx import ASGITransport, AsyncClient

    import backend.app as app_mod

    saved = os.environ.pop("DUT_PULSE_DSN", None)
    try:
        importlib.reload(app_mod)
        transport = ASGITransport(app=app_mod.app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            yield client
    finally:
        if saved is not None:
            os.environ["DUT_PULSE_DSN"] = saved
        importlib.reload(app_mod)
