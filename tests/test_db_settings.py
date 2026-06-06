"""settings table tests."""

from __future__ import annotations

import pytest

from backend.db import get_all_settings, get_setting, init_db, update_settings
from backend.settings_defaults import DEFAULTS


def test_defaults_when_empty() -> None:
    conn = init_db(":memory:")
    assert get_all_settings(conn) == DEFAULTS


def test_update_and_read_back() -> None:
    conn = init_db(":memory:")
    update_settings(conn, {"load_busy_thr": 0.7, "stale_days": 14})
    assert get_setting(conn, "load_busy_thr") == 0.7
    assert get_setting(conn, "stale_days") == 14
    assert get_setting(conn, "active_idle_min") == DEFAULTS["active_idle_min"]


def test_update_unknown_key_raises() -> None:
    conn = init_db(":memory:")
    with pytest.raises(ValueError):
        update_settings(conn, {"nonexistent": 1})


def test_get_unknown_key_raises() -> None:
    conn = init_db(":memory:")
    with pytest.raises(ValueError):
        get_setting(conn, "nonexistent")


def test_types_round_trip() -> None:
    conn = init_db(":memory:")
    update_settings(conn, {"webhook_url": "https://example.com"})
    assert get_setting(conn, "webhook_url") == "https://example.com"
    update_settings(conn, {"webhook_url": None})
    assert get_setting(conn, "webhook_url") is None
    update_settings(conn, {"sample_interval_sec": 30})
    assert isinstance(get_setting(conn, "sample_interval_sec"), int)
