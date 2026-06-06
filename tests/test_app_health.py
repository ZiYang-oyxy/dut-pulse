"""/health endpoint tests."""

from __future__ import annotations

from backend.version import __version__


async def test_health_ok(app_client) -> None:  # type: ignore[no-untyped-def]
    client, _ = app_client
    r = await client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"ok": True, "version": __version__}


async def test_health_503_when_dsn_missing(app_no_dsn) -> None:  # type: ignore[no-untyped-def]
    r = await app_no_dsn.get("/health")
    assert r.status_code == 503
    body = r.json()
    assert body["ok"] is False
    assert "DUT_PULSE_DSN" in body["error"]
