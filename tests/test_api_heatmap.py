"""compute_heatmap unit tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from backend.api.heatmap import (
    EMPTY_BUCKET,
    WINDOW_SPECS,
    compute_heatmap,
    compute_login_heatmap,
    compute_vacancy_rate,
)
from tests._seed import open_db, seed_host, seed_sample, seed_session


def test_window_specs_match_spec() -> None:
    assert WINDOW_SPECS["24h"] == (24, 3600)
    assert WINDOW_SPECS["7d"] == (84, 7200)
    assert WINDOW_SPECS["30d"] == (30, 86400)


def test_unknown_window_raises(tmp_path: Path) -> None:
    conn = open_db(tmp_path / "db.sqlite")
    with pytest.raises(ValueError):
        compute_heatmap(conn, [1], window="bad", now=1000)  # type: ignore[arg-type]


def test_empty_host_ids_returns_empty(tmp_path: Path) -> None:
    conn = open_db(tmp_path / "db.sqlite")
    assert compute_heatmap(conn, [], window="24h", now=1000) == {}


def test_empty_db_all_none(tmp_path: Path) -> None:
    conn = open_db(tmp_path / "db.sqlite")
    hid = seed_host(conn)
    out = compute_heatmap(conn, [hid], window="24h", now=1_700_000_000)
    assert len(out[hid]) == 24
    assert all(v == EMPTY_BUCKET for v in out[hid])


def test_24h_bucket_placement(tmp_path: Path) -> None:
    conn = open_db(tmp_path / "db.sqlite")
    hid = seed_host(conn)
    now = 1_700_000_000
    seed_sample(conn, hid, ts=now - 1800, state="BUSY")
    seed_sample(conn, hid, ts=now - 5400, state="FREE")
    out = compute_heatmap(conn, [hid], window="24h", now=now)
    arr = out[hid]
    assert arr[-1] == "BUSY"
    assert arr[-2] == "FREE"
    assert all(v == EMPTY_BUCKET for v in arr[:-2])


def test_dominant_priority_in_same_bucket(tmp_path: Path) -> None:
    conn = open_db(tmp_path / "db.sqlite")
    hid = seed_host(conn)
    now = 1_700_000_000
    seed_sample(conn, hid, ts=now - 100, state="FREE")
    seed_sample(conn, hid, ts=now - 200, state="BUSY")
    seed_sample(conn, hid, ts=now - 300, state="OCCUPIED")
    seed_sample(conn, hid, ts=now - 400, state="IDLE_R")
    out = compute_heatmap(conn, [hid], window="24h", now=now)
    assert out[hid][-1] == "BUSY"


def test_priority_idle_r_beats_occupied(tmp_path: Path) -> None:
    conn = open_db(tmp_path / "db.sqlite")
    hid = seed_host(conn)
    now = 1_700_000_000
    seed_sample(conn, hid, ts=now - 100, state="OCCUPIED")
    seed_sample(conn, hid, ts=now - 200, state="IDLE_R")
    out = compute_heatmap(conn, [hid], window="24h", now=now)
    assert out[hid][-1] == "IDLE_R"


def test_30d_bucket_count(tmp_path: Path) -> None:
    conn = open_db(tmp_path / "db.sqlite")
    hid = seed_host(conn)
    now = 1_700_000_000
    seed_sample(conn, hid, ts=now - 86400, state="BUSY")
    out = compute_heatmap(conn, [hid], window="30d", now=now)
    assert len(out[hid]) == 30
    assert out[hid][-2] == "BUSY"
    assert out[hid][-1] == EMPTY_BUCKET


def test_outside_window_excluded(tmp_path: Path) -> None:
    conn = open_db(tmp_path / "db.sqlite")
    hid = seed_host(conn)
    now = 1_700_000_000
    seed_sample(conn, hid, ts=now - 25 * 3600, state="BUSY")
    out = compute_heatmap(conn, [hid], window="24h", now=now)
    assert all(v == EMPTY_BUCKET for v in out[hid])


def test_multiple_hosts_one_query(tmp_path: Path) -> None:
    conn = open_db(tmp_path / "db.sqlite")
    h1 = seed_host(conn, hostname="h1", ssh_target="root@1.1.1.1")
    h2 = seed_host(conn, hostname="h2", ssh_target="root@2.2.2.2")
    now = 1_700_000_000
    seed_sample(conn, h1, ts=now - 1800, state="BUSY")
    seed_sample(conn, h2, ts=now - 1800, state="FREE")
    out = compute_heatmap(conn, [h1, h2], window="24h", now=now)
    assert out[h1][-1] == "BUSY"
    assert out[h2][-1] == "FREE"


# ── compute_vacancy_rate ──────────────────────────────────────────────


def test_vacancy_unknown_window_raises(tmp_path: Path) -> None:
    conn = open_db(tmp_path / "db.sqlite")
    with pytest.raises(ValueError):
        compute_vacancy_rate(conn, [1], window="bad", now=1000)  # type: ignore[arg-type]


def test_vacancy_empty_host_ids(tmp_path: Path) -> None:
    conn = open_db(tmp_path / "db.sqlite")
    assert compute_vacancy_rate(conn, [], window="24h", now=1000) == {}


def test_vacancy_all_free_is_one(tmp_path: Path) -> None:
    conn = open_db(tmp_path / "db.sqlite")
    hid = seed_host(conn)
    now = 1_700_000_000
    for off in (100, 200, 300):
        seed_sample(conn, hid, ts=now - off, state="FREE")
    out = compute_vacancy_rate(conn, [hid], window="24h", now=now)
    assert out[hid] == 1.0


def test_vacancy_mixed_ratio(tmp_path: Path) -> None:
    conn = open_db(tmp_path / "db.sqlite")
    hid = seed_host(conn)
    now = 1_700_000_000
    # 3 FREE + 1 BUSY，全部 reachable → 3/4
    seed_sample(conn, hid, ts=now - 100, state="FREE")
    seed_sample(conn, hid, ts=now - 200, state="FREE")
    seed_sample(conn, hid, ts=now - 300, state="FREE")
    seed_sample(conn, hid, ts=now - 400, state="BUSY")
    out = compute_vacancy_rate(conn, [hid], window="24h", now=now)
    assert out[hid] == 0.75


def test_vacancy_excludes_unreachable_from_denominator(tmp_path: Path) -> None:
    conn = open_db(tmp_path / "db.sqlite")
    hid = seed_host(conn)
    now = 1_700_000_000
    # 1 FREE(可达) + 1 UNREACH(不可达) → 分母只算 1 → 1.0
    seed_sample(conn, hid, ts=now - 100, state="FREE", reachable=True)
    seed_sample(conn, hid, ts=now - 200, state="UNREACH", reachable=False)
    out = compute_vacancy_rate(conn, [hid], window="24h", now=now)
    assert out[hid] == 1.0


def test_vacancy_no_reachable_samples_is_none(tmp_path: Path) -> None:
    conn = open_db(tmp_path / "db.sqlite")
    hid = seed_host(conn)
    now = 1_700_000_000
    seed_sample(conn, hid, ts=now - 100, state="UNREACH", reachable=False)
    out = compute_vacancy_rate(conn, [hid], window="24h", now=now)
    assert out[hid] is None


def test_vacancy_host_with_no_samples_absent(tmp_path: Path) -> None:
    conn = open_db(tmp_path / "db.sqlite")
    hid = seed_host(conn)
    out = compute_vacancy_rate(conn, [hid], window="24h", now=1_700_000_000)
    assert out.get(hid) is None  # 无任何样本 → 不在结果里 → .get None


def test_vacancy_outside_window_excluded(tmp_path: Path) -> None:
    conn = open_db(tmp_path / "db.sqlite")
    hid = seed_host(conn)
    now = 1_700_000_000
    seed_sample(conn, hid, ts=now - 25 * 3600, state="FREE")  # 窗口外
    out = compute_vacancy_rate(conn, [hid], window="24h", now=now)
    assert out.get(hid) is None


# ── compute_login_heatmap ─────────────────────────────────────────────


def test_login_unknown_window_raises(tmp_path: Path) -> None:
    conn = open_db(tmp_path / "db.sqlite")
    with pytest.raises(ValueError):
        compute_login_heatmap(conn, [1], window="bad", now=1000)  # type: ignore[arg-type]


def test_login_empty_host_ids(tmp_path: Path) -> None:
    conn = open_db(tmp_path / "db.sqlite")
    assert compute_login_heatmap(conn, [], window="24h", now=1000) == {}


def test_login_empty_db_all_zero(tmp_path: Path) -> None:
    conn = open_db(tmp_path / "db.sqlite")
    hid = seed_host(conn)
    out = compute_login_heatmap(conn, [hid], window="24h", now=1_700_000_000)
    assert len(out[hid]) == 24
    assert all(v == 0 for v in out[hid])


def test_login_bucket_placement(tmp_path: Path) -> None:
    conn = open_db(tmp_path / "db.sqlite")
    hid = seed_host(conn)
    now = 1_700_000_000
    # 最右桶(最新)放 2 次登录，倒数第二桶放 1 次
    seed_session(conn, hid, user="a", tty="pts/0", login_ts=now - 1800)
    seed_session(conn, hid, user="b", tty="pts/1", login_ts=now - 1700)
    seed_session(conn, hid, user="c", tty="pts/2", login_ts=now - 5400)
    out = compute_login_heatmap(conn, [hid], window="24h", now=now)
    arr = out[hid]
    assert arr[-1] == 2
    assert arr[-2] == 1
    assert all(v == 0 for v in arr[:-2])


def test_login_30d_bucket_count(tmp_path: Path) -> None:
    conn = open_db(tmp_path / "db.sqlite")
    hid = seed_host(conn)
    now = 1_700_000_000
    seed_session(conn, hid, login_ts=now - 86400)
    out = compute_login_heatmap(conn, [hid], window="30d", now=now)
    assert len(out[hid]) == 30
    assert out[hid][-2] == 1
    assert out[hid][-1] == 0


def test_login_outside_window_excluded(tmp_path: Path) -> None:
    conn = open_db(tmp_path / "db.sqlite")
    hid = seed_host(conn)
    now = 1_700_000_000
    seed_session(conn, hid, login_ts=now - 25 * 3600)  # 窗口外
    out = compute_login_heatmap(conn, [hid], window="24h", now=now)
    assert all(v == 0 for v in out[hid])


# ── compute_reboot_heatmap ────────────────────────────────────────────


from backend.api.heatmap import compute_reboot_heatmap  # noqa: E402
from backend.db import add_host, init_db, upsert_boot  # noqa: E402
from backend.models import HostIn  # noqa: E402


def test_compute_reboot_heatmap_basic_24h_bucketing() -> None:
    conn = init_db(":memory:")
    h = add_host(
        conn,
        HostIn(
            hostname="h",
            ssh_target="root@1",
            category=None,
            group_name=None,
            tags=[],
        ),
    )
    now = 2_000_000_000
    upsert_boot(conn, h.id, now - 3600)       # 1h 前
    upsert_boot(conn, h.id, now - 12 * 3600)  # 12h 前
    rb = compute_reboot_heatmap(conn, [h.id], window="24h", now=now)
    lg = compute_login_heatmap(conn, [h.id], window="24h", now=now)
    # 同窗口长度一致(便于前端三层条带逐桶对齐)
    assert len(rb[h.id]) == len(lg[h.id])
    # 总数 = 2
    assert sum(rb[h.id]) == 2


def test_compute_reboot_heatmap_empty_returns_zero_array() -> None:
    conn = init_db(":memory:")
    h = add_host(
        conn,
        HostIn(
            hostname="h",
            ssh_target="root@1",
            category=None,
            group_name=None,
            tags=[],
        ),
    )
    rb = compute_reboot_heatmap(conn, [h.id], window="24h", now=2_000_000_000)
    assert sum(rb[h.id]) == 0
    # 长度仍等于 buckets
    assert len(rb[h.id]) == 24


def test_compute_reboot_heatmap_no_hosts_returns_empty_dict() -> None:
    conn = init_db(":memory:")
    rb = compute_reboot_heatmap(conn, [], window="24h", now=2_000_000_000)
    assert rb == {}
