"""Shared pytest fixtures."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient

from backend.app import create_app
from backend.db import init_db
from backend.ssh_runner import FakeSshExecutor


@pytest.fixture()
def client(tmp_path: Path) -> Iterator[TestClient]:
    """A fresh TestClient on a freshly built app — avoids cross-test state."""
    db = tmp_path / "x.db"
    init_db(db).close()
    with TestClient(create_app(db)) as c:
        yield c


# ---- API integration fixtures (added by plan-04) ----


@pytest_asyncio.fixture()
async def api_client(tmp_path):  # type: ignore[no-untyped-def]
    """yield (httpx.AsyncClient, FastAPI app, db_path, FakeSshExecutor).

    Default: scheduler started (executor=Fake()). For schedulerless variant,
    use `api_client_no_scheduler`.
    """
    db = tmp_path / "db.sqlite"
    init_db(db).close()
    fx = FakeSshExecutor()
    app = create_app(db, executor=fx)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        async with app.router.lifespan_context(app):
            yield client, app, str(db), fx


@pytest_asyncio.fixture()
async def api_client_no_scheduler(tmp_path):  # type: ignore[no-untyped-def]
    db = tmp_path / "db.sqlite"
    init_db(db).close()
    app = create_app(db)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        async with app.router.lifespan_context(app):
            yield client, app, str(db)
