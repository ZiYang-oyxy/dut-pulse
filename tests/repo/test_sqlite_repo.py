"""SqliteRepo 端到端验证 —— 与现有 db.py 等价行为。"""

from __future__ import annotations

from pathlib import Path

import pytest

from backend.repo import make_repo
from backend.repo.sqlite_repo import SqliteRepo
from tests.repo._shared import assert_repo_roundtrip


async def test_make_repo_returns_sqlite(tmp_path: Path) -> None:
    repo = make_repo(f"sqlite:///{tmp_path/'a.db'}")
    assert isinstance(repo, SqliteRepo)
    await repo.init()
    await repo.close()


def test_make_repo_unknown_scheme_raises() -> None:
    with pytest.raises(ValueError):
        make_repo("mysql://x@y/z")
    with pytest.raises(ValueError):
        make_repo("not-a-dsn")


async def test_sqlite_repo_full_roundtrip(tmp_path: Path) -> None:
    repo = make_repo(f"sqlite:///{tmp_path/'r.db'}")
    await repo.init()
    await assert_repo_roundtrip(repo)
    await repo.close()


async def test_sqlite_repo_legacy_assertions(tmp_path: Path) -> None:
    """保留旧的 SQLite 专属断言 (prune 删数据等)。"""
    from backend.models import HostIn, HostPatch, SampleIn

    repo = make_repo(f"sqlite:///{tmp_path/'r.db'}")
    await repo.init()

    # ---- hosts CRUD ----
    h = await repo.add_host(HostIn(hostname="h1", ssh_target="root@h1", tags=["prod"]))
    assert h.id > 0 and h.hostname == "h1"
    assert (await repo.get_host(h.id)) is not None
    assert (await repo.get_host_by_target("root@h1")).id == h.id
    assert len(await repo.list_hosts()) == 1
    h2 = await repo.update_host(h.id, HostPatch(category="lab1"))
    assert h2.category == "lab1"

    # ---- sample + latest projection ----
    sid = await repo.insert_sample(
        h.id,
        SampleIn(ts=1000, reachable=True, state="FREE", load_5m=0.5, nproc=8),
    )
    assert sid > 0
    last = await repo.latest_sample(h.id)
    assert last is not None and last.state == "FREE"

    await repo.upsert_host_latest(
        h.id,
        ts=1000,
        state="FREE",
        reachable=True,
        load_5m=0.5,
        nproc=8,
        load_ratio=0.0625,
        disk_root_pct=10,
        mem_used_pct=20.0,
        active_users=0,
        min_idle_sec=None,
        top_user=None,
        top_user_from=None,
    )
    m = await repo.get_host_latest_map([h.id])
    assert m[h.id]["state"] == "FREE"

    # ---- state changes ----
    cid = await repo.record_state_change(h.id, 1000, None, "FREE")
    assert cid > 0

    # ---- sessions ----
    await repo.upsert_session(h.id, "alice", "1.2.3.4", "pts/0", 999, None)
    assert (await repo.latest_login_ts(h.id)) == 999
    assert (await repo.mark_open_sessions_closed(h.id, 1100)) == 1

    # ---- boots ----
    await repo.upsert_boot(h.id, 990)
    # 幂等
    await repo.upsert_boot(h.id, 990)

    # ---- settings ----
    s0 = await repo.get_all_settings()
    assert "retention_days" in s0
    s1 = await repo.update_settings({"retention_days": 30})
    assert s1["retention_days"] == 30

    # ---- prune ----
    # 测试数据用 ts=1000 (epoch 1970-01-01),远早于 retention 边界,会被删。
    res = await repo.prune_old_data(retention_days=90, raw_excerpt_keep_hours=24)
    assert res.deleted_samples == 1

    # ---- delete_host cascades ----
    assert await repo.delete_host(h.id) is True
    assert (await repo.get_host(h.id)) is None

    await repo.close()
