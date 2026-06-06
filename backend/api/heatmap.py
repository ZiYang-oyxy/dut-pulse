"""Heatmap bucket aggregation — one SQL picks the dominant state per bucket.

Bucket index: bucket_idx = (now - ts) // bucket_sec, so 0 = newest, buckets-1 = oldest.
Returned arrays are reversed so left=oldest, right=newest (frontend convention).
"""

from __future__ import annotations

import sqlite3
from typing import Any, Literal

Window = Literal["24h", "7d", "30d"]

# spec §5.2 windows
WINDOW_SPECS: dict[str, tuple[int, int]] = {
    "24h": (24, 3600),
    # 7d 用 2h 桶(84 个)而非 1h × 168。原因:首页热力条列宽 ~334px,168 桶 → 每桶
    # ~2px,密集到无法分辨/精确 hover(P1-3)。2h 粒度仍能体现日内变化,且与 24h
    # 共用 1h 边界(2h 桶在 even hour 起算),是密度与可读性的平衡点。
    "7d": (84, 7200),
    "30d": (30, 86400),
}

# Dominant priority when multiple states fall in same bucket
PRIORITY = ["BUSY", "IDLE_R", "OCCUPIED", "FREE", "UNREACH"]

# SQL 端 dominant 选择用的 priority-rank CASE 表达式,单一真相源出自上面的 PRIORITY,
# 避免在 Python 字典与 SQL 之间硬编码两份次序。未列出的 state 落到 ELSE 大 rank 兜底
# (PRIORITY 已含全部 5 态,ELSE 实际不触发)。
_PRIO_CASE = (
    "CASE state "
    + " ".join(f"WHEN '{s}' THEN {i}" for i, s in enumerate(PRIORITY))
    + f" ELSE {len(PRIORITY)} END"
)

EMPTY_BUCKET = "NONE"


def compute_heatmap_raw(
    conn: sqlite3.Connection,
    host_ids: list[int],
    window: Window,
    now: int,
) -> dict[int, list[str]]:
    """Original full-scan implementation — picks dominant state per bucket from
    raw samples across the entire window. Kept as the source of truth that
    compute_heatmap (materialized + trailing) must match."""
    if window not in WINDOW_SPECS:
        raise ValueError(f"unknown window: {window}")
    if not host_ids:
        return {}

    buckets, bucket_sec = WINDOW_SPECS[window]
    window_start = now - buckets * bucket_sec

    placeholders = ",".join("?" for _ in host_ids)
    sql = f"""
        WITH agg AS (
          SELECT host_id,
                 CAST((? - ts) / ? AS INTEGER) AS bucket_idx,
                 state,
                 {_PRIO_CASE} AS prio
          FROM samples
          WHERE host_id IN ({placeholders})
            AND ts >= ?
            AND ts <  ?
          GROUP BY host_id, bucket_idx, state
        ),
        ranked AS (
          SELECT host_id, bucket_idx, state,
                 ROW_NUMBER() OVER (
                   PARTITION BY host_id, bucket_idx ORDER BY prio ASC
                 ) AS rn
          FROM agg
        )
        SELECT host_id, bucket_idx, state FROM ranked WHERE rn = 1
    """
    args: list[Any] = [now, bucket_sec, *host_ids, window_start, now]
    rows = conn.execute(sql, args).fetchall()

    best: dict[tuple[int, int], str] = {(r["host_id"], r["bucket_idx"]): r["state"] for r in rows}

    out: dict[int, list[str]] = {}
    for hid in host_ids:
        arr = [EMPTY_BUCKET] * buckets
        for i in range(buckets):
            v = best.get((hid, i))
            if v is not None:
                arr[i] = v
        arr.reverse()
        out[hid] = arr

    return out


def _bucket_start_for_idx(now: int, bucket_sec: int, idx: int) -> int:
    """Bucket-start epoch for bucket_idx = (now - ts) // bucket_sec.

    Inverse: a sample with ts in [now - (idx+1)*bucket_sec + 1, now - idx*bucket_sec]
    falls in bucket_idx. We define bucket_start = now - (idx+1) * bucket_sec
    (left edge), and "completed" iff bucket_start + bucket_sec <= now (trailing
    bucket idx=0 is incomplete by definition until time advances).
    """
    return now - (idx + 1) * bucket_sec


def rollup_heatmap(
    conn: sqlite3.Connection,
    *,
    window: Window,
    now: int,
) -> int:
    """Materialize dominant state for every completed bucket of every host in
    the given window. Idempotent — uses INSERT OR IGNORE on the (host_id,
    window_kind, bucket_start) primary key, so already-rolled buckets are
    untouched. Returns inserted-row count.

    A bucket is "completed" iff its end time (bucket_start + bucket_sec) is
    strictly <= now. The trailing/incomplete bucket (idx=0) is never
    materialized; compute_heatmap reads it live from samples.
    """
    if window not in WINDOW_SPECS:
        raise ValueError(f"unknown window: {window}")
    buckets, bucket_sec = WINDOW_SPECS[window]
    # idx=0 is the trailing bucket (now-bucket_sec, now]. Completed buckets
    # are idx in [1, buckets-1].
    earliest_start = _bucket_start_for_idx(now, bucket_sec, buckets - 1)
    latest_completed_start = _bucket_start_for_idx(now, bucket_sec, 1)
    # Compute dominant per (host, completed-bucket) over raw samples.
    sql = f"""
        WITH agg AS (
          SELECT host_id,
                 (((? - ts) / ?) ) AS idx_int,
                 state,
                 {_PRIO_CASE} AS prio
          FROM samples
          WHERE ts >= ? AND ts < ?
          GROUP BY host_id, idx_int, state
        ),
        ranked AS (
          SELECT host_id, idx_int, state,
                 ROW_NUMBER() OVER (
                   PARTITION BY host_id, idx_int ORDER BY prio ASC
                 ) AS rn
          FROM agg
        )
        SELECT host_id, idx_int, state FROM ranked WHERE rn = 1
    """
    # Trailing bucket (idx 0) is excluded from rollup by upper-bound:
    # samples with ts in [earliest_start, latest_completed_start + bucket_sec)
    # i.e. ts < now - 0*bucket_sec but only those with idx >= 1 — easiest is
    # ts < now - 0 (i.e. < now) and idx_int >= 1 (filter in Python).
    rows = conn.execute(
        sql,
        (now, bucket_sec, earliest_start, now),
    ).fetchall()
    inserted = 0
    with conn:
        for r in rows:
            idx = int(r["idx_int"])
            if idx < 1 or idx >= buckets:
                continue
            bucket_start = _bucket_start_for_idx(now, bucket_sec, idx)
            # Safety: re-confirm completed.
            if bucket_start + bucket_sec > now:
                continue
            cur = conn.execute(
                "INSERT OR IGNORE INTO heatmap_buckets(host_id, window_kind, "
                "bucket_start, state) VALUES(?,?,?,?)",
                (r["host_id"], window, bucket_start, r["state"]),
            )
            inserted += cur.rowcount
    return inserted


def compute_heatmap(
    conn: sqlite3.Connection,
    host_ids: list[int],
    window: Window,
    now: int,
) -> dict[int, list[str]]:
    """Read dominant state per bucket: materialized table for completed buckets,
    fall back to raw samples for the trailing bucket (and any completed buckets
    not yet rolled up — the rollup job runs every few minutes, so a fresh host
    or a recently-restarted server may have unmaterialized completed buckets;
    we cover them via a raw fallback as well).
    """
    if window not in WINDOW_SPECS:
        raise ValueError(f"unknown window: {window}")
    if not host_ids:
        return {}

    buckets, bucket_sec = WINDOW_SPECS[window]
    window_start = now - buckets * bucket_sec

    placeholders = ",".join("?" for _ in host_ids)

    # 1) Read materialized completed buckets.
    mat_rows = conn.execute(
        f"SELECT host_id, bucket_start, state FROM heatmap_buckets "
        f"WHERE window_kind = ? AND bucket_start >= ? AND bucket_start < ? "
        f"AND host_id IN ({placeholders})",
        (window, window_start, now, *host_ids),
    ).fetchall()
    best: dict[tuple[int, int], str] = {}
    materialized_per_host: dict[int, set[int]] = {hid: set() for hid in host_ids}
    for r in mat_rows:
        idx = (now - r["bucket_start"]) // bucket_sec - 1
        if 0 <= idx < buckets:
            best[(r["host_id"], idx)] = r["state"]
            materialized_per_host[r["host_id"]].add(idx)

    # 2) Trailing bucket (idx=0) is never materialized. Always query its raw
    #    samples via a tight ts range — that's the steady-state hot path once
    #    rollup is caught up. We also include any unmaterialized completed
    #    buckets in the same pass (safety net for fresh hosts / stale rollup).
    trailing_start = now - bucket_sec
    raw_sql = f"""
        WITH agg AS (
          SELECT host_id,
                 CAST((? - ts) / ? AS INTEGER) AS bucket_idx,
                 state,
                 {_PRIO_CASE} AS prio
          FROM samples
          WHERE host_id IN ({placeholders})
            AND ts >= ? AND ts < ?
          GROUP BY host_id, bucket_idx, state
        ),
        ranked AS (
          SELECT host_id, bucket_idx, state,
                 ROW_NUMBER() OVER (
                   PARTITION BY host_id, bucket_idx ORDER BY prio ASC
                 ) AS rn
          FROM agg
        )
        SELECT host_id, bucket_idx, state FROM ranked WHERE rn = 1
    """
    # If every host has every completed bucket materialized, we can scan only
    # the trailing bucket. Otherwise widen to the full window so the safety
    # net catches gaps.
    fully_materialized = all(
        len(materialized_per_host[hid]) == buckets - 1 for hid in host_ids
    )
    raw_lo = trailing_start if fully_materialized else window_start
    raw_args: list[Any] = [now, bucket_sec, *host_ids, raw_lo, now]
    raw_rows = conn.execute(raw_sql, raw_args).fetchall()
    for r in raw_rows:
        key = (r["host_id"], r["bucket_idx"])
        # Don't overwrite a materialized completed bucket; matters only if a
        # late sample lands in a completed bucket after rollup, which is rare
        # and the materialized value is the rollup-time truth.
        best.setdefault(key, r["state"])

    out: dict[int, list[str]] = {}
    for hid in host_ids:
        arr = [EMPTY_BUCKET] * buckets
        for i in range(buckets):
            v = best.get((hid, i))
            if v is not None:
                arr[i] = v
        arr.reverse()
        out[hid] = arr

    return out


def compute_vacancy_rate(
    conn: sqlite3.Connection,
    host_ids: list[int],
    window: Window,
    now: int,
) -> dict[int, float | None]:
    """空置率 = FREE 样本 / 可达样本(reachable=1)，按原始 samples 精确算。

    分母排除 UNREACH/不可达样本。FREE 必然 reachable=1，故分子 ⊆ 分母，rate ∈ [0,1]。
    无可达样本(分母=0) → None（前端显示 '--' 且排序垫底）。
    窗口口径与 compute_heatmap 一致（同 WINDOW_SPECS / window_start）。
    """
    if window not in WINDOW_SPECS:
        raise ValueError(f"unknown window: {window}")
    if not host_ids:
        return {}

    buckets, bucket_sec = WINDOW_SPECS[window]
    window_start = now - buckets * bucket_sec

    placeholders = ",".join("?" for _ in host_ids)
    sql = f"""
        SELECT host_id,
               SUM(CASE WHEN state = 'FREE' THEN 1 ELSE 0 END) AS free_n,
               SUM(CASE WHEN reachable = 1  THEN 1 ELSE 0 END) AS reach_n
        FROM samples
        WHERE host_id IN ({placeholders})
          AND ts >= ?
          AND ts <  ?
        GROUP BY host_id
    """
    args: list[Any] = [*host_ids, window_start, now]
    rows = conn.execute(sql, args).fetchall()

    out: dict[int, float | None] = {}
    for r in rows:
        reach_n = r["reach_n"] or 0
        free_n = r["free_n"] or 0
        out[r["host_id"]] = (free_n / reach_n) if reach_n > 0 else None
    return out


def compute_login_heatmap(
    conn: sqlite3.Connection,
    host_ids: list[int],
    window: Window,
    now: int,
) -> dict[int, list[int]]:
    """登录频次热力 — 每个时间桶内 sessions.login_ts 的计数。

    bucket_idx / window_start / reverse 与 compute_heatmap 字面一致，保证两条热力条
    桶数与时间轴逐桶对齐。空桶 = 0（无 'NONE' 概念）。中心机探测连接不申请 PTY、
    parser 已过滤非 pts 记录，故 sessions 表天然只含真人交互登录，无需额外排除。
    """
    if window not in WINDOW_SPECS:
        raise ValueError(f"unknown window: {window}")
    if not host_ids:
        return {}

    buckets, bucket_sec = WINDOW_SPECS[window]
    window_start = now - buckets * bucket_sec

    placeholders = ",".join("?" for _ in host_ids)
    sql = f"""
        SELECT host_id,
               CAST((? - login_ts) / ? AS INTEGER) AS bucket_idx,
               COUNT(*) AS n
        FROM sessions
        WHERE host_id IN ({placeholders})
          AND login_ts >= ?
          AND login_ts <  ?
        GROUP BY host_id, bucket_idx
    """
    args: list[Any] = [now, bucket_sec, *host_ids, window_start, now]
    rows = conn.execute(sql, args).fetchall()

    counts: dict[tuple[int, int], int] = {}
    for r in rows:
        counts[(r["host_id"], r["bucket_idx"])] = r["n"]

    out: dict[int, list[int]] = {}
    for hid in host_ids:
        arr = [0] * buckets
        for i in range(buckets):
            v = counts.get((hid, i))
            if v is not None:
                arr[i] = v
        arr.reverse()
        out[hid] = arr

    return out


def compute_reboot_heatmap(
    conn: sqlite3.Connection,
    host_ids: list[int],
    window: Window,
    now: int,
) -> dict[int, list[int]]:
    """重启次数热力 — 每个时间桶内 boots.boot_ts 的计数。

    桶数 / window_start / reverse 与 compute_login_heatmap 字面一致，确保前端
    三层条带（重启 / 活跃 / 登录）逐桶时间轴对齐。
    """
    if window not in WINDOW_SPECS:
        raise ValueError(f"unknown window: {window}")
    if not host_ids:
        return {}

    buckets, bucket_sec = WINDOW_SPECS[window]
    window_start = now - buckets * bucket_sec

    placeholders = ",".join("?" for _ in host_ids)
    sql = f"""
        SELECT host_id,
               CAST((? - boot_ts) / ? AS INTEGER) AS bucket_idx,
               COUNT(*) AS n
        FROM boots
        WHERE host_id IN ({placeholders})
          AND boot_ts >= ?
          AND boot_ts <  ?
        GROUP BY host_id, bucket_idx
    """
    args: list[Any] = [now, bucket_sec, *host_ids, window_start, now]
    rows = conn.execute(sql, args).fetchall()

    counts: dict[tuple[int, int], int] = {}
    for r in rows:
        counts[(r["host_id"], r["bucket_idx"])] = r["n"]

    out: dict[int, list[int]] = {}
    for hid in host_ids:
        arr = [0] * buckets
        for i in range(buckets):
            v = counts.get((hid, i))
            if v is not None:
                arr[i] = v
        arr.reverse()
        out[hid] = arr

    return out
