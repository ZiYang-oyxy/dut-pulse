"""/health endpoint tests."""

from __future__ import annotations

import os

from backend.version import __version__


async def test_health_ok(app_client) -> None:  # type: ignore[no-untyped-def]
    client, _ = app_client
    r = await client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert body["version"] == __version__
    assert body["overlay"] == {
        "scope": "process",
        "process_id": os.getpid(),
        "enabled": False,
        "last_success_ts": None,
        "last_error_ts": None,
        "consecutive_failures": 0,
        "last_latency_ms": None,
        "last_result_count": 0,
        "last_operation": None,
        "last_error_type": None,
    }


async def test_health_503_when_dsn_missing(app_no_dsn) -> None:  # type: ignore[no-untyped-def]
    r = await app_no_dsn.get("/health")
    assert r.status_code == 503
    body = r.json()
    assert body["ok"] is False
    assert "DUT_PULSE_DSN" in body["error"]
