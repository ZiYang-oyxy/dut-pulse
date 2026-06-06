from __future__ import annotations

import time as _time
from pathlib import Path

import pytest

from backend.collector import AGG_CMD, sample_one
from backend.db import (
    add_host,
    get_host,
    init_db,
    latest_sample,
    recent_sessions,
    upsert_session,
)
from backend.models import HostIn
from backend.settings_defaults import DEFAULTS
from backend.ssh_runner import FakeSshExecutor

FIXTURES = Path(__file__).parent / "fixtures"


def _load(name: str) -> str:
    return (FIXTURES / name).read_text()


def _h(conn) -> int:
    return add_host(conn, HostIn(hostname="dut", ssh_target="root@1.1.1.1")).id


@pytest.mark.asyncio
async def test_busy_full_path() -> None:
    conn = init_db(":memory:")
    hid = _h(conn)
    host = get_host(conn, hid)
    fx = FakeSshExecutor({"root@1.1.1.1": (_load("sample_busy.txt"), 0)})
    res = await sample_one(host, fx, conn, dict(DEFAULTS), now=1_700_000_000)
    assert res.state == "BUSY" and res.error is None
    s = latest_sample(conn, hid)
    assert s and s.state == "BUSY"
    assert len(recent_sessions(conn, hid)) >= 1
    sc = conn.execute("SELECT COUNT(*) FROM state_changes WHERE host_id=?", (hid,)).fetchone()[0]
    assert sc == 1


@pytest.mark.asyncio
async def test_reasons_persisted_to_sample_row() -> None:
    """decision.reasons 应通过 collector → db 落到 latest_sample.reasons。"""
    conn = init_db(":memory:")
    hid = _h(conn)
    host = get_host(conn, hid)
    fx = FakeSshExecutor({"root@1.1.1.1": (_load("sample_busy.txt"), 0)})
    res = await sample_one(host, fx, conn, dict(DEFAULTS), now=1_700_000_000)
    assert res.reasons, "collector should return non-empty reasons"
    s = latest_sample(conn, hid)
    assert s is not None
    assert s.reasons == res.reasons
    assert any("BUSY" in r for r in s.reasons)


@pytest.mark.asyncio
async def test_unreach_when_executor_raises() -> None:
    conn = init_db(":memory:")
    hid = _h(conn)
    host = get_host(conn, hid)
    fx = FakeSshExecutor({"root@1.1.1.1": ConnectionError("refused")})
    res = await sample_one(host, fx, conn, dict(DEFAULTS), now=10_000)
    assert res.state == "UNREACH"
    assert res.error and "refused" in res.error
    s = latest_sample(conn, hid)
    assert s and s.state == "UNREACH" and s.reachable is False


@pytest.mark.asyncio
async def test_unreach_on_nonzero_exit() -> None:
    conn = init_db(":memory:")
    hid = _h(conn)
    host = get_host(conn, hid)
    fx = FakeSshExecutor({"root@1.1.1.1": ("", 255, "key denied")})
    res = await sample_one(host, fx, conn, dict(DEFAULTS), now=10_000)
    assert res.state == "UNREACH"
    assert res.error and "exit=255" in res.error
    assert "key denied" in res.error


@pytest.mark.asyncio
async def test_state_change_only_on_flip() -> None:
    conn = init_db(":memory:")
    hid = _h(conn)
    host = get_host(conn, hid)
    fx = FakeSshExecutor({"root@1.1.1.1": (_load("sample_free.txt"), 0)})
    await sample_one(host, fx, conn, dict(DEFAULTS), now=1)
    await sample_one(host, fx, conn, dict(DEFAULTS), now=2)
    n = conn.execute("SELECT COUNT(*) FROM state_changes WHERE host_id=?", (hid,)).fetchone()[0]
    assert n == 1


@pytest.mark.asyncio
async def test_state_change_recorded_on_flip() -> None:
    conn = init_db(":memory:")
    hid = _h(conn)
    host = get_host(conn, hid)
    fx_free = FakeSshExecutor({"root@1.1.1.1": (_load("sample_free.txt"), 0)})
    fx_busy = FakeSshExecutor({"root@1.1.1.1": (_load("sample_busy.txt"), 0)})
    await sample_one(host, fx_free, conn, dict(DEFAULTS), now=1)
    await sample_one(host, fx_busy, conn, dict(DEFAULTS), now=2)
    rows = conn.execute(
        "SELECT from_state, to_state FROM state_changes WHERE host_id=? ORDER BY ts",
        (hid,),
    ).fetchall()
    assert [(r["from_state"], r["to_state"]) for r in rows] == [
        (None, "FREE"),
        ("FREE", "BUSY"),
    ]


@pytest.mark.asyncio
async def test_agg_cmd_passed_to_executor() -> None:
    conn = init_db(":memory:")
    hid = _h(conn)
    host = get_host(conn, hid)
    fx = FakeSshExecutor({"root@1.1.1.1": ("", 0)})
    await sample_one(host, fx, conn, dict(DEFAULTS), now=1)
    assert fx.calls and fx.calls[0][1] == AGG_CMD


@pytest.mark.asyncio
async def test_sample_one_passes_jump_target_when_set() -> None:
    conn = init_db(":memory:")
    hid = add_host(
        conn,
        HostIn(
            hostname="dut1",
            ssh_target="root@1.1.1.1",
            jump_target="jump@192.0.2.1",
        ),
    ).id
    host = get_host(conn, hid)
    fx = FakeSshExecutor({("root@1.1.1.1", "jump@192.0.2.1"): (_load("sample_free.txt"), 0)})
    await sample_one(host, fx, conn, dict(DEFAULTS), now=1)
    assert fx.calls[-1][3] == "jump@192.0.2.1"


@pytest.mark.asyncio
async def test_sample_one_jump_target_none_when_unset() -> None:
    conn = init_db(":memory:")
    hid = _h(conn)
    host = get_host(conn, hid)
    fx = FakeSshExecutor({"root@1.1.1.1": (_load("sample_free.txt"), 0)})
    await sample_one(host, fx, conn, dict(DEFAULTS), now=1)
    assert fx.calls[-1][3] is None


@pytest.mark.asyncio
async def test_collector_never_raises_even_on_parse_crash(monkeypatch) -> None:
    conn = init_db(":memory:")
    hid = _h(conn)
    host = get_host(conn, hid)
    fx = FakeSshExecutor({"root@1.1.1.1": ("===HOST===\nx\n===END===\n", 0)})

    def boom(_: str) -> None:
        raise RuntimeError("simulated parse crash")

    monkeypatch.setattr("backend.collector.parse_all", boom)
    res = await sample_one(host, fx, conn, dict(DEFAULTS), now=1)
    assert res.state == "UNREACH"
    s = latest_sample(conn, hid)
    assert s is not None and s.state == "UNREACH"


@pytest.mark.asyncio
async def test_stale_picked_from_existing_sessions() -> None:
    conn = init_db(":memory:")
    hid = _h(conn)
    host = get_host(conn, hid)
    upsert_session(conn, hid, "old", None, "pts/0", login_ts=1, logout_ts=2)
    fx = FakeSshExecutor({"root@1.1.1.1": (_load("sample_unreach.txt"), 0)})
    cfg = {**DEFAULTS, "stale_days": 7}
    res = await sample_one(host, fx, conn, cfg, now=30 * 86400)
    assert res.stale is True


@pytest.mark.asyncio
async def test_sample_one_writes_boots():
    conn = init_db(":memory:")
    h = add_host(conn, HostIn(hostname="h1", ssh_target="root@1.1.1.1",
                              category="x", group_name="y", tags=[]))
    fake = FakeSshExecutor({"root@1.1.1.1": (_load("sample_reboot.txt"), 0)})
    await sample_one(h, fake, conn, dict(DEFAULTS), now=int(_time.time()))
    n = conn.execute("SELECT COUNT(*) FROM boots WHERE host_id=?", (h.id,)).fetchone()[0]
    assert n == 1
    # 第二次采样不重复计入 (UNIQUE 约束)
    await sample_one(h, fake, conn, dict(DEFAULTS), now=int(_time.time()) + 60)
    n = conn.execute("SELECT COUNT(*) FROM boots WHERE host_id=?", (h.id,)).fetchone()[0]
    assert n == 1


def test_agg_cmd_uses_last_n_200():
    assert "last -F -n 200" in AGG_CMD


class TestSampleMany:
    @pytest.mark.asyncio
    async def test_concurrency_capped(self) -> None:
        import asyncio as _aio

        from backend.collector import sample_many
        from backend.db import add_host, get_host, init_db
        from backend.models import HostIn

        conn = init_db(":memory:")
        hosts = []
        for i in range(20):
            h = add_host(conn, HostIn(hostname=f"h{i}", ssh_target=f"root@{i}.{i}.{i}.{i}"))
            hosts.append(get_host(conn, h.id))

        observer: list[int] = []
        responses = {h.ssh_target: ("===HOST===\nh\n===END===\n", 0) for h in hosts}
        fx = FakeSshExecutor(responses, delay=0.05, concurrency_observer=observer)

        peaks: list[int] = []
        stop_event = _aio.Event()

        async def watch() -> None:
            while not stop_event.is_set():
                peaks.append(len(observer))
                await _aio.sleep(0.005)

        cap = 4
        cfg = {**DEFAULTS, "ssh_concurrency": cap}
        watcher = _aio.create_task(watch())
        await sample_many(hosts, fx, conn, cfg, now=1)
        stop_event.set()
        watcher.cancel()
        try:
            await watcher
        except _aio.CancelledError:
            pass

        assert max(peaks) <= cap

    @pytest.mark.asyncio
    async def test_partial_failure_does_not_abort(self) -> None:
        from backend.collector import sample_many
        from backend.db import add_host, get_host, init_db
        from backend.models import HostIn

        conn = init_db(":memory:")
        a = get_host(conn, add_host(conn, HostIn(hostname="a", ssh_target="root@a")).id)
        b = get_host(conn, add_host(conn, HostIn(hostname="b", ssh_target="root@b")).id)
        fx = FakeSshExecutor(
            {
                "root@a": (_load("sample_free.txt"), 0),
                "root@b": ConnectionError("nope"),
            }
        )
        results = await sample_many([a, b], fx, conn, dict(DEFAULTS), now=1)
        states = {r.host_id: r.state for r in results}
        assert states[a.id] == "FREE"
        assert states[b.id] == "UNREACH"


# ========== Repo 路径 smoke：collector 接 Repo 而非 conn ==========

@pytest.mark.asyncio
async def test_collector_works_with_sqlite_repo() -> None:
    """sample_one 直接吃 SqliteRepo（绕开 _ConnAsRepo 适配路径）。"""
    from backend.repo import make_repo

    repo = make_repo("sqlite:///:memory:")
    await repo.init()
    try:
        from backend.models import HostIn

        host = await repo.add_host(HostIn(hostname="r", ssh_target="root@1.1.1.1"))
        fx = FakeSshExecutor({"root@1.1.1.1": (_load("sample_busy.txt"), 0)})
        res = await sample_one(host, fx, repo, dict(DEFAULTS), now=1_700_000_000)
        assert res.state == "BUSY"
        latest = await repo.latest_sample(host.id)
        assert latest is not None and latest.state == "BUSY"
        # host_latest 也应已 upsert
        m = await repo.get_host_latest_map([host.id])
        assert host.id in m and m[host.id]["state"] == "BUSY"
    finally:
        await repo.close()


@pytest.mark.asyncio
async def test_collector_sample_many_with_sqlite_repo() -> None:
    from backend.repo import make_repo

    repo = make_repo("sqlite:///:memory:")
    await repo.init()
    try:
        from backend.collector import sample_many
        from backend.models import HostIn

        a = await repo.add_host(HostIn(hostname="a", ssh_target="root@a"))
        b = await repo.add_host(HostIn(hostname="b", ssh_target="root@b"))
        fx = FakeSshExecutor(
            {
                "root@a": (_load("sample_free.txt"), 0),
                "root@b": ConnectionError("nope"),
            }
        )
        results = await sample_many([a, b], fx, repo, dict(DEFAULTS), now=1)
        states = {r.host_id: r.state for r in results}
        assert states[a.id] == "FREE"
        assert states[b.id] == "UNREACH"
    finally:
        await repo.close()
