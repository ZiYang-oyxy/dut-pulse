"""GET / PATCH /api/settings."""

from __future__ import annotations

import pytest

from backend.settings_defaults import DEFAULTS


@pytest.mark.asyncio
async def test_get_settings_returns_defaults(api_client) -> None:
    client, _, _, _ = api_client
    r = await client.get("/api/settings")
    assert r.status_code == 200
    body = r.json()
    for k, v in DEFAULTS.items():
        assert body[k] == v


@pytest.mark.asyncio
async def test_patch_partial_then_visible(api_client) -> None:
    client, _, _, _ = api_client
    r = await client.patch("/api/settings", json={"load_busy_thr": 0.7, "stale_days": 14})
    assert r.status_code == 200
    body = r.json()
    assert body["load_busy_thr"] == 0.7
    assert body["stale_days"] == 14
    assert body["active_idle_min"] == DEFAULTS["active_idle_min"]

    r2 = await client.get("/api/settings")
    assert r2.json()["load_busy_thr"] == 0.7


@pytest.mark.asyncio
async def test_patch_unknown_key_422(api_client) -> None:
    client, _, _, _ = api_client
    r = await client.patch("/api/settings", json={"definitely_not_a_key": 1})
    assert r.status_code == 422
    body = r.json()
    assert "unknown settings keys" in body["error"]


@pytest.mark.asyncio
async def test_patch_empty_body_422(api_client) -> None:
    client, _, _, _ = api_client
    r = await client.patch("/api/settings", json={})
    assert r.status_code == 422
    assert r.json()["error"] == "empty patch body"


@pytest.mark.asyncio
async def test_patch_webhook_url_nullable(api_client) -> None:
    client, _, _, _ = api_client
    r = await client.patch("/api/settings", json={"webhook_url": "https://example.com"})
    assert r.json()["webhook_url"] == "https://example.com"
    r2 = await client.patch("/api/settings", json={"webhook_url": None})
    assert r2.json()["webhook_url"] is None
