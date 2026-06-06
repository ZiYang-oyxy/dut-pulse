"""api_client fixture self-check."""

from __future__ import annotations

import pytest


@pytest.mark.asyncio
async def test_api_client_health(api_client) -> None:
    client, app, db_path, fx = api_client
    r = await client.get("/health")
    assert r.status_code == 200
    assert r.json()["ok"] is True
    assert app.state.scheduler is not None
    assert db_path.endswith(".sqlite")


@pytest.mark.asyncio
async def test_api_client_no_scheduler_health(api_client_no_scheduler) -> None:
    client, app, _ = api_client_no_scheduler
    r = await client.get("/health")
    assert r.status_code == 200
    assert getattr(app.state, "scheduler", None) is None
