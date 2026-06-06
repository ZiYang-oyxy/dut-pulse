"""hosts CRUD tests."""

from __future__ import annotations

import sqlite3

import pytest

from backend.db import (
    add_host,
    delete_host,
    get_host,
    get_host_by_target,
    init_db,
    list_hosts,
    update_host,
)
from backend.models import HostIn, HostPatch


def _make_host(**over) -> HostIn:
    base = dict(hostname="dut-1", ssh_target="root@1.1.1.1", category="zhly", tags=["a"])
    base.update(over)
    return HostIn(**base)


def test_add_and_get() -> None:
    conn = init_db(":memory:")
    h = add_host(conn, _make_host(), now=1000)
    assert h.id > 0 and h.hostname == "dut-1"
    assert h.tags == ["a"]
    assert h.created_at == 1000 and h.updated_at == 1000
    assert get_host(conn, h.id) == h
    assert get_host_by_target(conn, "root@1.1.1.1") == h
    assert get_host(conn, 9999) is None


def test_duplicate_target_fails() -> None:
    conn = init_db(":memory:")
    add_host(conn, _make_host())
    with pytest.raises(sqlite3.IntegrityError):
        add_host(conn, _make_host())


def test_list_filters_enabled() -> None:
    conn = init_db(":memory:")
    a = add_host(conn, _make_host(hostname="a", ssh_target="root@a", enabled=True))
    b = add_host(conn, _make_host(hostname="b", ssh_target="root@b", enabled=False))
    assert {h.id for h in list_hosts(conn)} == {a.id, b.id}
    assert {h.id for h in list_hosts(conn, enabled_only=True)} == {a.id}


def test_update_partial_keeps_other_fields() -> None:
    conn = init_db(":memory:")
    h = add_host(conn, _make_host(group_name="t1"), now=1000)
    after = update_host(conn, h.id, HostPatch(tags=["x", "y"]), now=2000)
    assert after is not None
    assert after.tags == ["x", "y"]
    assert after.group_name == "t1"
    assert after.created_at == 1000
    assert after.updated_at == 2000


def test_add_host_without_jump_target_stores_null() -> None:
    conn = init_db(":memory:")
    h = add_host(conn, _make_host())
    assert h.jump_target is None
    row = conn.execute("SELECT jump_target FROM hosts WHERE id=?", (h.id,)).fetchone()
    assert row["jump_target"] is None


def test_add_host_with_jump_target_round_trip() -> None:
    conn = init_db(":memory:")
    h = add_host(conn, _make_host(jump_target="user@jump.example.com"))
    assert h.jump_target == "user@jump.example.com"
    fetched = get_host(conn, h.id)
    assert fetched is not None
    assert fetched.jump_target == "user@jump.example.com"


def test_update_host_set_and_clear_jump_target() -> None:
    conn = init_db(":memory:")
    h = add_host(conn, _make_host(), now=1000)
    after_set = update_host(conn, h.id, HostPatch(jump_target="user@jump.example.com"), now=2000)
    assert after_set is not None
    assert after_set.jump_target == "user@jump.example.com"
    after_clear = update_host(conn, h.id, HostPatch(jump_target=None), now=3000)
    assert after_clear is not None
    assert after_clear.jump_target is None


def test_delete_cascades_samples() -> None:
    conn = init_db(":memory:")
    h = add_host(conn, _make_host())
    conn.execute(
        "INSERT INTO samples(host_id, ts, reachable, state) VALUES(?, ?, ?, ?)",
        (h.id, 1, 1, "FREE"),
    )
    assert delete_host(conn, h.id) is True
    assert conn.execute("SELECT COUNT(*) FROM samples").fetchone()[0] == 0
