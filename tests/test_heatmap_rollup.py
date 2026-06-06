"""heatmap rollup — materialization matches raw computation bucket-by-bucket."""

from __future__ import annotations

from pathlib import Path

import pytest

from backend.api.heatmap import (
    WINDOW_SPECS,
    compute_heatmap,
    compute_heatmap_raw,
    rollup_heatmap,
)
from tests._seed import open_db, seed_host, seed_sample


def _seed_24h_pattern(conn, hid: int, now: int) -> None:
    """Spread some samples across multiple 1h buckets in the last 24h."""
    buckets, bucket_sec = WINDOW_SPECS["24h"]
    # For each of the last `buckets-1` (skip the trailing/incomplete bucket)
    # full buckets, drop two samples — one BUSY and one FREE — so dominant
    # picks BUSY by priority.
    for i in range(1, buckets):
        bucket_start = now - i * bucket_sec
        seed_sample(conn, hid, ts=bucket_start + 10, state="BUSY")
        seed_sample(conn, hid, ts=bucket_start + 200, state="FREE")
    # And one sample in the trailing (incomplete) bucket — should be picked up
    # by the trailing-raw query, not by the materialized table.
    trailing_start = now - 0 * bucket_sec  # within current bucket
    seed_sample(conn, hid, ts=trailing_start - 30, state="OCCUPIED")


@pytest.mark.parametrize("window", ["24h", "7d", "30d"])
def test_materialized_matches_raw(tmp_path: Path, window: str) -> None:
    conn = open_db(tmp_path / "db.sqlite")
    hid = seed_host(conn, hostname="h", ssh_target="root@1.1.1.1")
    now = 1_700_000_000
    # Seed across the window. Use 24h pattern density for all windows; 7d/30d
    # buckets are larger so multiple samples land in the same bucket but
    # dominant logic stays well-defined.
    _seed_24h_pattern(conn, hid, now)

    raw = compute_heatmap_raw(conn, [hid], window=window, now=now)  # type: ignore[arg-type]
    rollup_heatmap(conn, window=window, now=now)  # type: ignore[arg-type]
    mat = compute_heatmap(conn, [hid], window=window, now=now)  # type: ignore[arg-type]
    assert mat[hid] == raw[hid], f"window={window}: materialized != raw"


def test_rollup_idempotent(tmp_path: Path) -> None:
    conn = open_db(tmp_path / "db.sqlite")
    hid = seed_host(conn, hostname="h", ssh_target="root@1.1.1.1")
    now = 1_700_000_000
    _seed_24h_pattern(conn, hid, now)
    rollup_heatmap(conn, window="24h", now=now)
    n1 = conn.execute(
        "SELECT COUNT(*) FROM heatmap_buckets WHERE host_id=? AND window_kind='24h'",
        (hid,),
    ).fetchone()[0]
    rollup_heatmap(conn, window="24h", now=now)
    n2 = conn.execute(
        "SELECT COUNT(*) FROM heatmap_buckets WHERE host_id=? AND window_kind='24h'",
        (hid,),
    ).fetchone()[0]
    assert n1 == n2 and n1 > 0


def test_rollup_only_completed_buckets(tmp_path: Path) -> None:
    """The trailing/incomplete bucket must NOT be persisted (its state can still flip)."""
    conn = open_db(tmp_path / "db.sqlite")
    hid = seed_host(conn, hostname="h", ssh_target="root@1.1.1.1")
    now = 1_700_000_000
    _seed_24h_pattern(conn, hid, now)
    rollup_heatmap(conn, window="24h", now=now)
    # buckets in the materialized table: their start time + bucket_sec must be <= now.
    bucket_sec = WINDOW_SPECS["24h"][1]
    rows = conn.execute(
        "SELECT bucket_start FROM heatmap_buckets WHERE host_id=? AND window_kind='24h'",
        (hid,),
    ).fetchall()
    assert rows
    for r in rows:
        assert r["bucket_start"] + bucket_sec <= now


def test_compute_heatmap_uses_trailing_raw(tmp_path: Path) -> None:
    """Even with no rollup, compute_heatmap reflects samples in the trailing bucket."""
    conn = open_db(tmp_path / "db.sqlite")
    hid = seed_host(conn, hostname="h", ssh_target="root@1.1.1.1")
    now = 1_700_000_000
    seed_sample(conn, hid, ts=now - 30, state="BUSY")  # in trailing bucket
    out = compute_heatmap(conn, [hid], window="24h", now=now)
    # Right-most cell (newest) should be BUSY thanks to trailing-raw query.
    assert out[hid][-1] == "BUSY"
