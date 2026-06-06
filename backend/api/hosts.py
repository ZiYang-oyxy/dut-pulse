"""hosts endpoints.

* GET  /api/hosts                       — list + filters + heatmap
* GET  /api/hosts/{id}                  — detail (Task 4.8)
* POST /api/hosts/{id}/sample-now       — priority queue (Task 4.10)
"""

from __future__ import annotations

import json
import sqlite3
import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from backend.api.heatmap import (
    WINDOW_SPECS,
    Window,
    compute_heatmap,
    compute_login_heatmap,
    compute_reboot_heatmap,
    compute_vacancy_rate,
)
from backend.api.schemas import (
    HostCurrent,
    HostDetail,
    HostInfo,
    HostKpi,
    HostListItem,
    HostListResponse,
    SampleNowResponse,
    SessionItem,
    TimelineSegment,
)
from backend.db import (
    get_host,
    get_host_latest_map,
    latest_login_ts,
    latest_sample,
    list_state_changes,
    recent_sessions,
)
from backend.deps import get_conn, get_db_settings, get_scheduler

router = APIRouter(prefix="/api/hosts", tags=["hosts"])


def _cpu_busy_pct(load_5m: float | None, nproc: int | None) -> float | None:
    """由 5 分钟负载折算 CPU 繁忙度 %(0..100)。

    load/nproc 是多核归一化的算力压力,截断到 100。CPU 不再单独采集
    (vmstat 已移除),用 load 折算避免与 LOAD 指标重叠。
    """
    if load_5m is None or not nproc or nproc <= 0:
        return None
    return round(min(100.0, load_5m / nproc * 100), 1)


_DEFAULT_WINDOW = Query(default="24h")
_DEFAULT_DETAIL_WINDOW = Query(default="7d")


@router.get("", response_model=HostListResponse)
def list_hosts_endpoint(
    conn: sqlite3.Connection = Depends(get_conn),  # noqa: B008
    cfg: dict[str, Any] = Depends(get_db_settings),  # noqa: B008
    category: list[str] = Query(default=[]),  # noqa: B006,B008 — FastAPI 多值
    group: list[str] = Query(default=[]),  # noqa: B006,B008 — FastAPI 多值
    tag: list[str] = Query(default=[]),  # noqa: B006,B008 — FastAPI 多值
    state: list[str] = Query(default=[]),  # noqa: B006,B008 — FastAPI 多值
    q: str | None = Query(default=None),
    window: Window = _DEFAULT_WINDOW,
    limit: int = Query(default=200, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
) -> HostListResponse:
    if window not in WINDOW_SPECS:
        raise HTTPException(status_code=422, detail=f"invalid window: {window}")

    where = ["enabled = 1"]
    args: list[Any] = []
    if category:
        placeholders = ",".join("?" for _ in category)
        where.append(f"category IN ({placeholders})")
        args.extend(category)
    if group:
        placeholders = ",".join("?" for _ in group)
        where.append(f"group_name IN ({placeholders})")
        args.extend(group)
    if q is not None:
        where.append("(hostname LIKE ? OR ssh_target LIKE ?)")
        args.append(f"%{q}%")
        args.append(f"%{q}%")
    if tag:
        # 多值 OR 语义:任一 tag 命中即通过
        tag_clauses = " OR ".join("tags LIKE ?" for _ in tag)
        where.append(f"({tag_clauses})")
        for t in tag:
            args.append(f'%"{t}"%')

    rows = conn.execute(
        f"SELECT * FROM hosts WHERE {' AND '.join(where)} ORDER BY id ASC",
        args,
    ).fetchall()
    if not rows:
        return HostListResponse(hosts=[], total=0, limit=limit, offset=offset)

    host_ids = [r["id"] for r in rows]

    # 当前态从 host_latest 投影读 —— 主键查 O(主机数),不再做 ROW_NUMBER 全表窗口扫。
    # 投影字段(state/load_5m/nproc/load_ratio/disk_root_pct/mem_used_pct/active_users/
    # min_idle_sec/top_user/top_user_from)与 HostCurrent 构造所需一致。
    sample_by_host = get_host_latest_map(conn, host_ids)

    # 先定每个候选 host 的当前状态,据此把 state 过滤下推:得到 kept_ids 后,
    # 后续聚合只跑这批,避免为最终被过滤掉的行白算 heatmap。
    cur_state_by_host = {
        hid: (sample_by_host[hid]["state"] if hid in sample_by_host else "UNREACH")
        for hid in host_ids
    }
    if state:
        kept_ids = [hid for hid in host_ids if cur_state_by_host[hid] in state]
    else:
        kept_ids = host_ids
    # 分页发生在 state 过滤之后、heatmap/vacancy/login 聚合之前 ——
    # 保证 total 反映过滤后总量,且只对本页 host 跑重聚合。
    total = len(kept_ids)
    page_ids = kept_ids[offset : offset + limit]
    kept_ids = page_ids
    kept_set = set(kept_ids)

    now = int(time.time())

    if kept_ids:
        kept_ph = ",".join("?" for _ in kept_ids)
        last_login_sql = f"""
            SELECT host_id, MAX(login_ts) AS last_login
            FROM sessions WHERE host_id IN ({kept_ph})
            GROUP BY host_id
        """
        last_login = {
            r["host_id"]: r["last_login"] for r in conn.execute(last_login_sql, kept_ids).fetchall()
        }
        heatmap = compute_heatmap(conn, kept_ids, window=window, now=now)
        vacancy = compute_vacancy_rate(conn, kept_ids, window=window, now=now)
        login_heatmap = compute_login_heatmap(conn, kept_ids, window=window, now=now)
        reboot_heatmap = compute_reboot_heatmap(conn, kept_ids, window=window, now=now)
    else:
        last_login = {}
        heatmap = {}
        vacancy = {}
        login_heatmap = {}
        reboot_heatmap = {}

    stale_threshold = int(cfg["stale_days"]) * 86400
    items: list[HostListItem] = []
    for r in rows:
        hid = r["id"]
        if hid not in kept_set:
            continue
        s = sample_by_host.get(hid)
        if s is None:
            cur_state = "UNREACH"
            current = HostCurrent()
        else:
            cur_state = s["state"]
            current = HostCurrent(
                load_ratio=s["load_ratio"],
                load_5m=s["load_5m"],
                nproc=s["nproc"],
                active_users=s["active_users"],
                min_idle_sec=s["min_idle_sec"],
                top_user=s["top_user"],
                top_user_from=s["top_user_from"],
                disk_root_pct=s["disk_root_pct"],
                cpu_busy_pct=_cpu_busy_pct(s["load_5m"], s["nproc"]),
                mem_used_pct=s["mem_used_pct"],
                last_login_ts=last_login.get(hid),
            )

        ll = last_login.get(hid)
        stale = (ll is None) or (now - ll) > stale_threshold

        items.append(
            HostListItem(
                id=hid,
                hostname=r["hostname"],
                ssh_target=r["ssh_target"],
                jump_target=r["jump_target"],
                category=r["category"],
                group=r["group_name"],
                tags=json.loads(r["tags"]) if r["tags"] else [],
                state=cur_state,  # type: ignore[arg-type]
                stale=stale,
                current=current,
                heatmap=heatmap.get(hid, []),
                vacancy_rate=vacancy.get(hid),
                login_heatmap=login_heatmap.get(hid, []),
                reboot_heatmap=reboot_heatmap.get(hid, []),
            )
        )

    return HostListResponse(hosts=items, total=total, limit=limit, offset=offset)


@router.get("/{host_id}", response_model=HostDetail)
def host_detail_endpoint(
    host_id: int,
    conn: sqlite3.Connection = Depends(get_conn),  # noqa: B008
    cfg: dict[str, Any] = Depends(get_db_settings),  # noqa: B008
    window: Window = _DEFAULT_DETAIL_WINDOW,
) -> HostDetail:
    if window not in WINDOW_SPECS:
        raise HTTPException(status_code=422, detail=f"invalid window: {window}")

    host = get_host(conn, host_id)
    if host is None:
        raise HTTPException(status_code=404, detail="host not found")

    now = int(time.time())
    buckets, bucket_sec = WINDOW_SPECS[window]
    window_start = now - buckets * bucket_sec

    latest = conn.execute(
        "SELECT * FROM samples WHERE host_id = ? ORDER BY ts DESC LIMIT 1",
        (host_id,),
    ).fetchone()

    cur_state = latest["state"] if latest else "UNREACH"

    reasons: list[str] = []
    if latest is not None:
        keys = latest.keys() if hasattr(latest, "keys") else []
        if "reasons_json" in keys and latest["reasons_json"]:
            try:
                parsed_reasons = json.loads(latest["reasons_json"])
                if isinstance(parsed_reasons, list):
                    reasons = [str(x) for x in parsed_reasons]
            except (json.JSONDecodeError, TypeError):
                reasons = []

    win_rows = conn.execute(
        """
        SELECT COUNT(*) AS logins, COUNT(DISTINCT user) AS users
        FROM sessions WHERE host_id = ? AND login_ts >= ?
        """,
        (host_id, window_start),
    ).fetchone()

    kpi = HostKpi(
        load_ratio=latest["load_ratio"] if latest else None,
        load_5m=latest["load_5m"] if latest else None,
        nproc=latest["nproc"] if latest else None,
        active_users=latest["active_users"] if latest else None,
        min_idle_sec=latest["min_idle_sec"] if latest else None,
        disk_root_pct=latest["disk_root_pct"] if latest else None,
        disk_root_free_gb=None,
        cpu_busy_pct=_cpu_busy_pct(
            latest["load_5m"] if latest else None,
            latest["nproc"] if latest else None,
        ),
        mem_used_pct=latest["mem_used_pct"] if latest else None,
        users_7d=int(win_rows["users"] or 0),
        logins_7d=int(win_rows["logins"] or 0),
    )

    changes = list_state_changes(conn, host_id, since=window_start, limit=10000)
    changes_asc = list(reversed(changes))
    raw_segs: list[tuple[int, str, int]] = []
    for i, c in enumerate(changes_asc):
        next_ts = changes_asc[i + 1]["ts"] if i + 1 < len(changes_asc) else now
        raw_segs.append((c["ts"], c["to_state"], max(0, next_ts - c["ts"])))

    # 30d 窗口下原始 state_changes 可能上千条(碎片化为 sub-second 抖动),
    # 直出会让前端 SVG 渲染近万节点(P0)。这里先做无损相邻同状态合并,
    # 再按 bucket_sec/60 阈值过滤短段(被前一段吸收时长),最后兜一个 1000 段硬上限。
    short_thr = max(1, bucket_sec // 60)
    merged: list[list[Any]] = []  # [ts, state, duration_sec]
    for ts, st, dur in raw_segs:
        if merged and merged[-1][1] == st:
            merged[-1][2] += dur
        elif merged and dur < short_thr:
            merged[-1][2] += dur
        else:
            merged.append([ts, st, dur])
    # 合并后再扫一遍,清理因短段吸收形成的同状态相邻
    compacted: list[list[Any]] = []
    for seg in merged:
        if compacted and compacted[-1][1] == seg[1]:
            compacted[-1][2] += seg[2]
        else:
            compacted.append(seg)

    MAX_SEGS = 1000
    if len(compacted) > MAX_SEGS:
        # 极端情况:按时长选 top-(MAX_SEGS-1) 长段保留,其余并入前一段
        keep_idx = set(
            sorted(range(len(compacted)), key=lambda k: compacted[k][2], reverse=True)[
                : MAX_SEGS - 1
            ]
        )
        keep_idx.add(0)
        squeezed: list[list[Any]] = []
        for i, seg in enumerate(compacted):
            if i in keep_idx and (not squeezed or squeezed[-1][1] != seg[1]):
                squeezed.append(seg)
            elif squeezed:
                squeezed[-1][2] += seg[2]
            else:
                squeezed.append(seg)
        compacted = squeezed

    timeline: list[TimelineSegment] = [
        TimelineSegment(ts=ts, state=st, duration_sec=dur) for ts, st, dur in compacted
    ]

    sess_rows = recent_sessions(conn, host_id, limit=10)
    sessions: list[SessionItem] = []
    for s in sess_rows:
        logout = s["logout_ts"]
        end = logout if logout is not None else now
        sessions.append(
            SessionItem(
                user=s["user"],
                from_ip=s["from_ip"],
                login_ts=s["login_ts"],
                logout_ts=logout,
                duration_sec=max(0, end - s["login_ts"]),
                alive=(logout is None),
            )
        )

    ll = latest_login_ts(conn, host_id)
    stale = (ll is None) or (now - ll) > int(cfg["stale_days"]) * 86400

    return HostDetail(
        host=HostInfo(
            id=host.id,
            hostname=host.hostname,
            ssh_target=host.ssh_target,
            jump_target=host.jump_target,
            category=host.category,
            group=host.group_name,
            tags=host.tags,
            enabled=host.enabled,
            notes=host.notes,
            state=cur_state,  # type: ignore[arg-type]
            stale=stale,
        ),
        kpi=kpi,
        reasons=reasons,
        timeline=timeline,
        sessions=sessions,
    )


@router.post("/{host_id}/sample-now", response_model=SampleNowResponse)
async def sample_now_endpoint(
    host_id: int,
    conn: sqlite3.Connection = Depends(get_conn),  # noqa: B008
    sched=Depends(get_scheduler),  # type: ignore[no-untyped-def]  # noqa: B008
) -> SampleNowResponse:
    host = get_host(conn, host_id)
    if host is None or not host.enabled:
        raise HTTPException(status_code=404, detail="host not found")

    await sched.enqueue_priority(host_id)
    await sched.drain_priority()

    latest = latest_sample(conn, host_id)
    if latest is None:
        return SampleNowResponse(ok=False, state="UNREACH", ts=0, error="no sample produced")

    return SampleNowResponse(
        ok=(latest.state != "UNREACH"),
        state=latest.state,  # type: ignore[arg-type]
        ts=latest.ts,
        error=latest.error,
    )
