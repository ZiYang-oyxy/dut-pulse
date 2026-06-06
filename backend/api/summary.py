"""GET /api/summary

5 状态计数 + STALE flag 计数。STALE 是叠加 flag(spec §4.1)。
total 仅算 enabled hosts。
"""

from __future__ import annotations

import json
import sqlite3
import time
from typing import Any

from fastapi import APIRouter, Depends

from backend.api.schemas import FacetsResponse, SummaryCounts, SummaryResponse
from backend.deps import get_conn, get_db_settings

router = APIRouter(prefix="/api", tags=["summary"])


@router.get("/summary", response_model=SummaryResponse)
def get_summary(
    conn: sqlite3.Connection = Depends(get_conn),  # noqa: B008
    cfg: dict[str, Any] = Depends(get_db_settings),  # noqa: B008
) -> SummaryResponse:
    rows = conn.execute(
        """
        WITH latest AS (
          SELECT s.host_id, s.state, s.ts,
                 ROW_NUMBER() OVER (PARTITION BY s.host_id ORDER BY s.ts DESC) AS rn
          FROM samples s
          JOIN hosts h ON h.id = s.host_id
          WHERE h.enabled = 1
        )
        SELECT host_id, state, ts FROM latest WHERE rn = 1
        """
    ).fetchall()

    counts = {"BUSY": 0, "OCCUPIED": 0, "IDLE_R": 0, "FREE": 0, "UNREACH": 0, "STALE": 0}
    last_sample_ts: int | None = None
    for r in rows:
        counts[r["state"]] = counts.get(r["state"], 0) + 1
        if last_sample_ts is None or r["ts"] > last_sample_ts:
            last_sample_ts = r["ts"]

    total = conn.execute("SELECT COUNT(*) AS c FROM hosts WHERE enabled = 1").fetchone()["c"]

    stale_days = int(cfg["stale_days"])
    threshold_sec = stale_days * 86400
    stale_rows = conn.execute(
        """
        SELECT h.id AS host_id,
               (SELECT MAX(login_ts) FROM sessions WHERE host_id = h.id) AS last_login
        FROM hosts h
        WHERE h.enabled = 1
        """
    ).fetchall()
    now_ts = last_sample_ts if last_sample_ts is not None else int(time.time())
    for r in stale_rows:
        ll = r["last_login"]
        if ll is None or (now_ts - ll) > threshold_sec:
            counts["STALE"] += 1

    return SummaryResponse(
        last_sample_ts=last_sample_ts,
        counts=SummaryCounts(**counts),
        total=int(total),
    )


@router.get("/facets", response_model=FacetsResponse)
def get_facets(
    conn: sqlite3.Connection = Depends(get_conn),  # noqa: B008
) -> FacetsResponse:
    """筛选下拉的全集 —— 与 list_hosts 的 ?category/?group/?tag 解耦。

    取自全部 enabled hosts;tags 存为 JSON 数组,需展开。
    """
    rows = conn.execute(
        "SELECT category, group_name, tags FROM hosts WHERE enabled = 1"
    ).fetchall()
    categories: set[str] = set()
    groups: set[str] = set()
    tags: set[str] = set()
    for r in rows:
        if r["category"]:
            categories.add(r["category"])
        if r["group_name"]:
            groups.add(r["group_name"])
        raw = r["tags"]
        if raw:
            try:
                for t in json.loads(raw):
                    if isinstance(t, str) and t:
                        tags.add(t)
            except (ValueError, TypeError):
                continue
    return FacetsResponse(
        categories=sorted(categories),
        groups=sorted(groups),
        tags=sorted(tags),
    )
