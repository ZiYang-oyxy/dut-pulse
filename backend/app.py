"""DUT Pulse FastAPI 应用 —— PG-only。

读路径的 SQL(summary / hosts / heatmap / detail / settings)直接内联在路由里,
对照前端实际请求 endpoint 的最小集:

* GET /health
* GET /api/summary
* GET /api/facets
* GET /api/hosts            (含 ?window/?state/... 过滤)
* GET /api/hosts/{id}       (单机详情)
* GET /api/settings
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import JSONResponse

from backend.overlay import HostRef, OverlayTelemetry, load_overlay_provider, normalize_overlay
from backend.repo import Repo, make_repo
from backend.repo.repo import PgRepo
from backend.version import __version__

log = logging.getLogger("dut_pulse.app")

DASHBOARD_WINDOW_SPECS = {
    "24h": (24, 3600),
    "7d": (28, 21600),
    "30d": (30, 86400),
}


def _overlay_telemetry(app: FastAPI) -> OverlayTelemetry:
    telemetry = getattr(app.state, "overlay_telemetry", None)
    if telemetry is None:
        telemetry = OverlayTelemetry(enabled=getattr(app.state, "overlay", None) is not None)
        app.state.overlay_telemetry = telemetry
    return telemetry


def _cpu_busy_pct(cpu_idle_pct: Any) -> Any:
    # 唯一来源:/proc/stat 双采样(parser.parse_cpu_idle_pct)。
    # 早期版本曾用 load_5m/nproc×100 兜底,但 load 包含 D 状态、且会被大机器稀释,
    # 不是真实 CPU 占用率,会误导用户(192 核机 load=1120 会被算成 100%)。
    if cpu_idle_pct is None:
        return None
    return round(max(0.0, min(100.0, 100.0 - float(cpu_idle_pct))), 1)


async def _apply_overlay_markers(
    app: FastAPI, host_dicts: list[dict[str, Any]], now_ts: int
) -> None:
    """给 host 列表 fail-open 拌 overlay.marker。app.state.overlay 为 None 时不动。"""
    provider = getattr(app.state, "overlay", None)
    if provider is None:
        return
    timeout = getattr(app.state, "overlay_timeout", 1.0)
    telemetry = _overlay_telemetry(app)
    started = time.perf_counter()
    try:
        refs = [
            HostRef(id=h["id"], hostname=h["hostname"], group=h["group"], category=h["category"])
            for h in host_dicts
        ]
        raw = await asyncio.wait_for(provider.fetch_markers(refs, now_ts), timeout)
        result_count = 0
        for h in host_dicts:
            ov = normalize_overlay(raw.get(h["id"])) if isinstance(raw, dict) else None
            if ov is not None:
                h["overlay"] = ov
                result_count += 1
        telemetry.success(
            ts=int(time.time()),
            latency_ms=(time.perf_counter() - started) * 1000,
            result_count=result_count,
            operation="markers",
        )
    except Exception as exc:
        telemetry.failure(
            ts=int(time.time()),
            latency_ms=(time.perf_counter() - started) * 1000,
            error=exc,
            operation="markers",
        )
        log.warning("overlay fetch_markers failed: %r", exc)


async def _fetch_overlay_host(app: FastAPI, ref: Any, now_ts: int) -> dict[str, Any] | None:
    """详情页 fail-open 拿单 host overlay dict;失败返回 None。"""
    provider = getattr(app.state, "overlay", None)
    if provider is None:
        return None
    timeout = getattr(app.state, "overlay_timeout", 1.0)
    telemetry = _overlay_telemetry(app)
    started = time.perf_counter()
    try:
        raw = await asyncio.wait_for(provider.fetch_host(ref, now_ts), timeout)
        normalized = normalize_overlay(raw)
        telemetry.success(
            ts=int(time.time()),
            latency_ms=(time.perf_counter() - started) * 1000,
            result_count=len(normalized.get("entries", [])) if normalized else 0,
            operation="host",
        )
        return normalized
    except Exception as exc:
        telemetry.failure(
            ts=int(time.time()),
            latency_ms=(time.perf_counter() - started) * 1000,
            error=exc,
            operation="host",
        )
        log.warning("overlay fetch_host failed: %r", exc)
        return None


def _make_lifespan(dsn: str):
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        repo = make_repo(dsn)
        await repo.init()
        app.state.repo = repo
        log.info("lifespan: repo initialized (%s)", type(repo).__name__)

        app.state.overlay = load_overlay_provider()
        app.state.overlay_telemetry = OverlayTelemetry(enabled=app.state.overlay is not None)
        app.state.overlay_timeout = float(os.environ.get("DUT_PULSE_OVERLAY_TIMEOUT_SEC", "1.0"))

        sched = None
        # 默认起 scheduler;DUT_PULSE_SCHED=0 跳过 (本地起读路径自测用)。
        if os.environ.get("DUT_PULSE_SCHED", "1") == "1":
            try:
                from backend.scheduler import Scheduler
                from backend.ssh_runner import AsyncSshExecutor

                sched = Scheduler(repo, AsyncSshExecutor())
                await sched.start()
                app.state.scheduler = sched
                log.info("lifespan: scheduler started")
            except Exception:
                log.exception("lifespan: scheduler start failed; continuing read-only")
                sched = None
        else:
            log.info("lifespan: scheduler skipped (DUT_PULSE_SCHED=0)")

        try:
            yield
        finally:
            if sched is not None:
                try:
                    await sched.shutdown()
                    log.info("lifespan: scheduler shut down")
                except Exception:
                    log.exception("lifespan: scheduler shutdown error")
            await repo.close()

    return lifespan


def create_app(dsn: str, *, static_dir: str | None = None) -> FastAPI:
    app = FastAPI(
        title="DUT Pulse",
        version=__version__,
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
        lifespan=_make_lifespan(dsn),
    )
    app.state.dsn = dsn

    @app.get("/health")
    async def health() -> dict[str, Any]:
        return {
            "ok": True,
            "version": __version__,
            "overlay": _overlay_telemetry(app).snapshot(),
        }

    # ---- summary ----
    @app.get("/api/summary")
    async def summary() -> dict[str, Any]:
        repo: Repo = app.state.repo
        if not isinstance(repo, PgRepo):
            raise HTTPException(500, "expected PgRepo backend")
        async with repo.pool.acquire() as c:
            rows = await c.fetch(
                """
                SELECT hl.host_id, hl.state, hl.ts
                FROM host_latest hl JOIN hosts h ON h.id = hl.host_id
                WHERE h.enabled = TRUE
                """
            )
            total = int(await c.fetchval("SELECT COUNT(*) FROM hosts WHERE enabled = TRUE"))
            stale_days_v = await c.fetchval("SELECT value FROM settings WHERE key='stale_days'")
            stale_rows = await c.fetch(
                """
                SELECT h.id AS host_id,
                       (SELECT MAX(login_ts) FROM sessions WHERE host_id=h.id) AS last_login
                FROM hosts h WHERE h.enabled = TRUE
                """
            )
        from backend.settings_defaults import DEFAULTS

        if stale_days_v is None:
            stale_days = int(DEFAULTS["stale_days"])
        else:
            import json as _json

            stale_days = int(
                _json.loads(stale_days_v) if isinstance(stale_days_v, str) else stale_days_v
            )

        counts = {
            "BUSY": 0,
            "OCCUPIED": 0,
            "IDLE_R": 0,
            "FREE": 0,
            "UNREACH": 0,
            "AUTHFAIL": 0,
            "STALE": 0,
        }
        last_sample_ts: int | None = None
        for r in rows:
            counts[r["state"]] = counts.get(r["state"], 0) + 1
            if last_sample_ts is None or r["ts"] > last_sample_ts:
                last_sample_ts = r["ts"]
        now_ts = last_sample_ts if last_sample_ts is not None else int(time.time())
        threshold = stale_days * 86400
        for r in stale_rows:
            ll = r["last_login"]
            if ll is None or (now_ts - ll) > threshold:
                counts["STALE"] += 1
        return {
            "last_sample_ts": last_sample_ts,
            "counts": counts,
            "total": total,
        }

    # ---- facets ----
    @app.get("/api/facets")
    async def facets() -> dict[str, Any]:
        repo: PgRepo = app.state.repo  # type: ignore[assignment]
        async with repo.pool.acquire() as c:
            rows = await c.fetch(
                "SELECT category, group_name, tags FROM hosts WHERE enabled = TRUE"
            )
        cats: set[str] = set()
        grps: set[str] = set()
        tags: set[str] = set()
        import json as _json

        for r in rows:
            if r["category"]:
                cats.add(r["category"])
            if r["group_name"]:
                grps.add(r["group_name"])
            t = r["tags"]
            if t is not None:
                if isinstance(t, str):
                    try:
                        t = _json.loads(t)
                    except (TypeError, ValueError):
                        t = []
                if isinstance(t, list):
                    for it in t:
                        if isinstance(it, str) and it:
                            tags.add(it)
        return {
            "categories": sorted(cats),
            "groups": sorted(grps),
            "tags": sorted(tags),
        }

    # ---- hosts list (含 heatmap) ----
    @app.get("/api/hosts")
    async def list_hosts(
        window: str = Query("24h"),
        state: list[str] | None = Query(None),  # noqa: B008
        category: list[str] | None = Query(None),  # noqa: B008
        group: list[str] | None = Query(None),  # noqa: B008
        tag: list[str] | None = Query(None),  # noqa: B008
        q: str | None = Query(None),
        limit: int | None = Query(None),
        offset: int = Query(0),
    ) -> dict[str, Any]:
        repo: PgRepo = app.state.repo  # type: ignore[assignment]
        if window not in DASHBOARD_WINDOW_SPECS:
            raise HTTPException(400, f"unknown window: {window}")
        buckets, bucket_sec = DASHBOARD_WINDOW_SPECS[window]
        now = int(time.time())
        window_start = now - buckets * bucket_sec

        import json as _json  # 函数内统一可见

        # ---- where clause ----
        where: list[str] = ["h.enabled = TRUE"]
        args: list[Any] = []
        i = 1
        if state:
            where.append(f"hl.state = ANY(${i}::text[])")
            args.append(state)
            i += 1
        if category:
            where.append(f"h.category = ANY(${i}::text[])")
            args.append(category)
            i += 1
        if group:
            where.append(f"h.group_name = ANY(${i}::text[])")
            args.append(group)
            i += 1
        if tag:
            where.append(f"h.tags @> ${i}::jsonb")
            args.append(_json.dumps(tag))
            i += 1
        if q:
            where.append(f"(h.hostname ILIKE ${i} OR h.ssh_target ILIKE ${i + 1})")
            args.extend([f"%{q}%", f"%{q}%"])
            i += 2
        where_sql = " WHERE " + " AND ".join(where)
        base = f"FROM hosts h LEFT JOIN host_latest hl ON hl.host_id=h.id{where_sql}"

        async with repo.pool.acquire() as c:
            total = int(await c.fetchval(f"SELECT COUNT(*) {base}", *args))
            order_lim = " ORDER BY h.hostname"
            if limit is not None:
                order_lim += f" LIMIT {int(limit)} OFFSET {int(offset)}"
            host_rows = await c.fetch(
                f"SELECT h.*, hl.ts AS latest_ts, hl.state AS latest_state, "
                f"hl.reachable AS latest_reachable, hl.load_5m AS latest_load_5m, "
                f"hl.nproc AS latest_nproc, hl.load_ratio AS latest_load_ratio, "
                f"hl.cpu_idle_pct AS latest_cpu_idle_pct, "
                f"hl.disk_root_pct AS latest_disk_root_pct, "
                f"hl.mem_used_pct AS latest_mem_used_pct, "
                f"hl.active_users AS latest_active_users, "
                f"hl.min_idle_sec AS latest_min_idle_sec, "
                f"hl.top_user AS latest_top_user, "
                f"hl.top_user_from AS latest_top_user_from "
                f"{base}{order_lim}",
                *args,
            )
            host_ids = [r["id"] for r in host_rows]

            # ---- heatmap (per-bucket state distribution) ----
            # 桶内可能跨多个 state(例如 1h 桶内既有 BUSY 也有 FREE 的 sample)。
            # 返回时:单状态桶 → 字符串(向后兼容旧前端);多状态桶 → {dom, dist}。
            # dom 仍按 PRIORITY 选最忙的(与历史染色行为一致),dist 是 state→count。
            heatmap: dict[int, list[Any]] = {}
            login_hm: dict[int, list[int]] = {}
            reboot_hm: dict[int, list[int]] = {}
            if host_ids:
                PRIORITY = ["BUSY", "IDLE_R", "OCCUPIED", "FREE", "AUTHFAIL", "UNREACH"]
                prio_idx = {s: i for i, s in enumerate(PRIORITY)}
                hm_sql = """
                    SELECT host_id,
                           (($1 - ts) / $2)::int AS bucket_idx,
                           state,
                           COUNT(*)::int AS n
                    FROM samples
                    WHERE host_id = ANY($3::bigint[])
                      AND ts >= $4 AND ts < $5
                    GROUP BY host_id, bucket_idx, state
                """
                hm_rows = await c.fetch(hm_sql, now, bucket_sec, host_ids, window_start, now)
                # (hid, bidx) → {state: n}
                dist_map: dict[tuple[int, int], dict[str, int]] = {}
                for r in hm_rows:
                    key = (r["host_id"], r["bucket_idx"])
                    dist_map.setdefault(key, {})[r["state"]] = r["n"]
                for hid in host_ids:
                    arr: list[Any] = ["NONE"] * buckets
                    for k in range(buckets):
                        d = dist_map.get((hid, k))
                        if not d:
                            continue
                        if len(d) == 1:
                            arr[k] = next(iter(d))
                        else:
                            dom = min(d.keys(), key=lambda s: prio_idx.get(s, len(PRIORITY)))
                            arr[k] = {"dom": dom, "dist": d}
                    arr.reverse()
                    heatmap[hid] = arr
                # login + reboot
                login_rows = await c.fetch(
                    """
                    SELECT host_id, (($1 - login_ts)/$2)::int AS bucket_idx, COUNT(*) AS n
                    FROM sessions
                    WHERE host_id = ANY($3::bigint[]) AND login_ts >= $4 AND login_ts < $5
                    GROUP BY host_id, bucket_idx
                    """,
                    now,
                    bucket_sec,
                    host_ids,
                    window_start,
                    now,
                )
                lcounts: dict[tuple[int, int], int] = {
                    (r["host_id"], r["bucket_idx"]): r["n"] for r in login_rows
                }
                for hid in host_ids:
                    arr_l = [0] * buckets
                    for k in range(buckets):
                        arr_l[k] = lcounts.get((hid, k), 0)
                    arr_l.reverse()
                    login_hm[hid] = arr_l
                boot_rows = await c.fetch(
                    """
                    SELECT host_id, (($1 - boot_ts)/$2)::int AS bucket_idx, COUNT(*) AS n
                    FROM boots
                    WHERE host_id = ANY($3::bigint[]) AND boot_ts >= $4 AND boot_ts < $5
                    GROUP BY host_id, bucket_idx
                    """,
                    now,
                    bucket_sec,
                    host_ids,
                    window_start,
                    now,
                )
                bcounts: dict[tuple[int, int], int] = {
                    (r["host_id"], r["bucket_idx"]): r["n"] for r in boot_rows
                }
                for hid in host_ids:
                    arr_b = [0] * buckets
                    for k in range(buckets):
                        arr_b[k] = bcounts.get((hid, k), 0)
                    arr_b.reverse()
                    reboot_hm[hid] = arr_b

                # ---- last_login per host (用于 stale 判定 + current.last_login_ts) ----
                ll_rows = await c.fetch(
                    """
                    SELECT host_id, MAX(login_ts) AS ll
                    FROM sessions
                    WHERE host_id = ANY($1::bigint[])
                    GROUP BY host_id
                    """,
                    host_ids,
                )
                last_login: dict[int, int] = {
                    r["host_id"]: r["ll"] for r in ll_rows if r["ll"] is not None
                }
            else:
                last_login = {}

            # ---- stale_threshold from settings ----
            stale_days_v = await c.fetchval("SELECT value FROM settings WHERE key='stale_days'")
            from backend.settings_defaults import DEFAULTS as _DEFAULTS

            if stale_days_v is None:
                _stale_days = int(_DEFAULTS["stale_days"])
            else:
                _stale_days = int(
                    _json.loads(stale_days_v) if isinstance(stale_days_v, str) else stale_days_v
                )
            stale_threshold = _stale_days * 86400

        # ---- assemble output (契约对齐 backend.api.hosts) ----
        hosts_out: list[dict[str, Any]] = []
        for r in host_rows:
            d = dict(r)
            tags_raw = d.get("tags")
            if isinstance(tags_raw, str):
                try:
                    tags_v = _json.loads(tags_raw)
                except (TypeError, ValueError):
                    tags_v = []
            elif tags_raw is None:
                tags_v = []
            else:
                tags_v = tags_raw
            hid = d["id"]
            ll = last_login.get(hid)
            stale = (ll is None) or ((now - ll) > stale_threshold)
            cur_state = d.get("latest_state") or "UNREACH"
            current = {
                "load_ratio": d.get("latest_load_ratio"),
                "load_5m": d.get("latest_load_5m"),
                "nproc": d.get("latest_nproc"),
                "active_users": d.get("latest_active_users"),
                "min_idle_sec": d.get("latest_min_idle_sec"),
                "top_user": d.get("latest_top_user"),
                "top_user_from": d.get("latest_top_user_from"),
                "disk_root_pct": d.get("latest_disk_root_pct"),
                "cpu_busy_pct": _cpu_busy_pct(d.get("latest_cpu_idle_pct")),
                "mem_used_pct": d.get("latest_mem_used_pct"),
                "last_login_ts": ll,
            }
            hosts_out.append(
                {
                    "id": hid,
                    "hostname": d["hostname"],
                    "ssh_target": d["ssh_target"],
                    "jump_target": d.get("jump_target"),
                    "category": d.get("category"),
                    # 注意:前端字段是 `group`,不是 group_name
                    "group": d.get("group_name"),
                    "tags": tags_v,
                    "state": cur_state,
                    "stale": stale,
                    "current": current,
                    "heatmap": heatmap.get(hid, ["NONE"] * buckets),
                    "vacancy_rate": None,
                    "login_heatmap": login_hm.get(hid, [0] * buckets),
                    "reboot_heatmap": reboot_hm.get(hid, [0] * buckets),
                }
            )
        await _apply_overlay_markers(app, hosts_out, now)
        return {
            "hosts": hosts_out,
            "total": total,
            "window": window,
            "limit": limit,
            "offset": offset,
        }

    # ---- single host detail (契约对齐 backend.api.hosts.host_detail_endpoint) ----
    @app.get("/api/hosts/{host_id}")
    async def get_host(host_id: int, window: str = Query("7d")) -> dict[str, Any]:
        repo: PgRepo = app.state.repo  # type: ignore[assignment]
        # 详情页"钻取"语义:桶比首页更细 — 24h=1h/桶,7d=1h/桶,30d=1d/桶。
        # 首页 7d/30d 是 6h、1d 桶,详情页用更细桶让用户看到日内/日级波动。
        WINDOW_SPECS = {"24h": (24, 3600), "7d": (168, 3600), "30d": (30, 86400)}
        if window not in WINDOW_SPECS:
            raise HTTPException(422, f"invalid window: {window}")
        bucket_count, bucket_sec = WINDOW_SPECS[window]
        now = int(time.time())
        window_start = now - bucket_count * bucket_sec

        import json as _json

        async with repo.pool.acquire() as c:
            host = await c.fetchrow("SELECT * FROM hosts WHERE id=$1", host_id)
            if host is None:
                raise HTTPException(404, "host not found")
            latest = await c.fetchrow(
                "SELECT * FROM samples WHERE host_id=$1 ORDER BY ts DESC LIMIT 1",
                host_id,
            )
            win_row = await c.fetchrow(
                'SELECT COUNT(*) AS logins, COUNT(DISTINCT "user") AS users '
                "FROM sessions WHERE host_id=$1 AND login_ts>=$2",
                host_id,
                window_start,
            )
            changes_rows = await c.fetch(
                "SELECT ts, to_state FROM state_changes WHERE host_id=$1 AND ts>=$2 "
                "ORDER BY ts DESC",
                host_id,
                window_start,
            )
            sess_rows = await c.fetch(
                'SELECT "user", from_ip, login_ts, logout_ts FROM sessions '
                "WHERE host_id=$1 ORDER BY login_ts DESC LIMIT 10",
                host_id,
            )
            ll_v = await c.fetchval("SELECT MAX(login_ts) FROM sessions WHERE host_id=$1", host_id)
            stale_days_v = await c.fetchval("SELECT value FROM settings WHERE key='stale_days'")

            # ---- buckets:登录 / 重启频次 + 登录明细(每桶最多 5 条 + 溢出计数) ----
            # 桶索引方向 = "0=最远 (window_start),count-1=最近 (now 一侧)"
            # 与首页 reverse 后的方向一致,但公式直接用 (ts - window_start) / bucket_sec 推。
            login_count_rows = await c.fetch(
                """
                SELECT ((login_ts - $1) / $2)::int AS idx, COUNT(*) AS n
                FROM sessions
                WHERE host_id = $3 AND login_ts >= $1 AND login_ts < $4
                GROUP BY idx
                """,
                window_start,
                bucket_sec,
                host_id,
                now,
            )
            boot_count_rows = await c.fetch(
                """
                SELECT ((boot_ts - $1) / $2)::int AS idx, COUNT(*) AS n
                FROM boots
                WHERE host_id = $3 AND boot_ts >= $1 AND boot_ts < $4
                GROUP BY idx
                """,
                window_start,
                bucket_sec,
                host_id,
                now,
            )
            login_detail_rows = await c.fetch(
                """
                WITH ranked AS (
                  SELECT "user", login_ts, from_ip,
                         ((login_ts - $1) / $2)::int AS idx,
                         ROW_NUMBER() OVER (
                           PARTITION BY ((login_ts - $1) / $2)::int
                           ORDER BY login_ts DESC
                         ) AS rn
                  FROM sessions
                  WHERE host_id = $3 AND login_ts >= $1 AND login_ts < $4
                )
                SELECT idx, rn, "user", login_ts, from_ip
                FROM ranked
                ORDER BY idx, rn
                """,
                window_start,
                bucket_sec,
                host_id,
                now,
            )

        from backend.settings_defaults import DEFAULTS as _DEF

        stale_days = (
            int(_DEF["stale_days"])
            if stale_days_v is None
            else int(_json.loads(stale_days_v) if isinstance(stale_days_v, str) else stale_days_v)
        )

        cur_state = latest["state"] if latest else "UNREACH"
        reasons: list[str] = []
        if latest is not None and latest["reasons_json"]:
            try:
                rj = latest["reasons_json"]
                parsed = _json.loads(rj) if isinstance(rj, str) else rj
                if isinstance(parsed, list):
                    reasons = [str(x) for x in parsed]
            except (ValueError, TypeError):
                reasons = []

        kpi = {
            "load_ratio": latest["load_ratio"] if latest else None,
            "load_5m": latest["load_5m"] if latest else None,
            "nproc": latest["nproc"] if latest else None,
            "active_users": latest["active_users"] if latest else None,
            "min_idle_sec": latest["min_idle_sec"] if latest else None,
            "disk_root_pct": latest["disk_root_pct"] if latest else None,
            "disk_root_free_gb": None,
            "cpu_busy_pct": _cpu_busy_pct(latest["cpu_idle_pct"] if latest else None),
            "mem_used_pct": latest["mem_used_pct"] if latest else None,
            "users_7d": int(win_row["users"] or 0),
            "logins_7d": int(win_row["logins"] or 0),
        }

        # ---- timeline 合并 (与 backend.api.hosts 同算法) ----
        changes_asc = list(reversed(list(changes_rows)))
        raw_segs: list[tuple[int, str, int]] = []
        for i, ch in enumerate(changes_asc):
            next_ts = changes_asc[i + 1]["ts"] if i + 1 < len(changes_asc) else now
            raw_segs.append((ch["ts"], ch["to_state"], max(0, next_ts - ch["ts"])))
        short_thr = max(1, bucket_sec // 60)
        merged: list[list[Any]] = []
        for ts, st, dur in raw_segs:
            if merged and merged[-1][1] == st:
                merged[-1][2] += dur
            elif merged and dur < short_thr:
                merged[-1][2] += dur
            else:
                merged.append([ts, st, dur])
        compacted: list[list[Any]] = []
        for seg in merged:
            if compacted and compacted[-1][1] == seg[1]:
                compacted[-1][2] += seg[2]
            else:
                compacted.append(seg)
        MAX_SEGS = 1000
        if len(compacted) > MAX_SEGS:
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
        timeline = [{"ts": ts, "state": st, "duration_sec": dur} for ts, st, dur in compacted]

        sessions: list[dict[str, Any]] = []
        for s in sess_rows:
            logout = s["logout_ts"]
            end = logout if logout is not None else now
            sessions.append(
                {
                    "user": s["user"],
                    "from_ip": s["from_ip"],
                    "login_ts": s["login_ts"],
                    "logout_ts": logout,
                    "duration_sec": max(0, end - s["login_ts"]),
                    "alive": (logout is None),
                }
            )

        # ---- buckets:组装登录/重启计数与登录明细 ----
        login_arr = [0] * bucket_count
        for r in login_count_rows:
            i = r["idx"]
            if 0 <= i < bucket_count:
                login_arr[i] = r["n"]
        reboot_arr = [0] * bucket_count
        for r in boot_count_rows:
            i = r["idx"]
            if 0 <= i < bucket_count:
                reboot_arr[i] = r["n"]
        login_detail: list[list[dict[str, Any]]] = [[] for _ in range(bucket_count)]
        login_overflow = [0] * bucket_count
        for r in login_detail_rows:
            i = r["idx"]
            if not (0 <= i < bucket_count):
                continue
            if r["rn"] <= 5:
                login_detail[i].append(
                    {
                        "user": r["user"],
                        "login_ts": r["login_ts"],
                        "from_ip": r["from_ip"],
                    }
                )
            else:
                login_overflow[i] += 1
        buckets_out = {
            "count": bucket_count,
            "bucket_sec": bucket_sec,
            "start_ts": window_start,
            "login": login_arr,
            "reboot": reboot_arr,
            "login_detail": login_detail,
            "login_overflow": login_overflow,
        }

        stale = (ll_v is None) or ((now - ll_v) > stale_days * 86400)
        d = dict(host)
        tags_raw = d.get("tags")
        if isinstance(tags_raw, str):
            try:
                tags_v = _json.loads(tags_raw)
            except (TypeError, ValueError):
                tags_v = []
        else:
            tags_v = tags_raw or []

        result: dict[str, Any] = {
            "host": {
                "id": d["id"],
                "hostname": d["hostname"],
                "ssh_target": d["ssh_target"],
                "jump_target": d.get("jump_target"),
                "category": d.get("category"),
                "group": d.get("group_name"),
                "tags": tags_v,
                "enabled": bool(d.get("enabled")),
                "notes": d.get("notes"),
                "state": cur_state,
                "stale": stale,
            },
            "kpi": kpi,
            "reasons": reasons,
            "timeline": timeline,
            "sessions": sessions,
            "buckets": buckets_out,
        }
        _ov = await _fetch_overlay_host(
            app,
            HostRef(
                id=d["id"],
                hostname=d["hostname"],
                group=d.get("group_name"),
                category=d.get("category"),
            ),
            now,
        )
        if _ov is not None:
            result["overlay"] = _ov
        return result

    # ---- insights: utilization ranking ----
    @app.get("/api/insights/utilization")
    async def insights_utilization(
        window: str = Query("7d"),
        category: list[str] | None = Query(None),  # noqa: B008
        group: list[str] | None = Query(None),  # noqa: B008
        tag: list[str] | None = Query(None),  # noqa: B008
        q: str | None = Query(None),
    ) -> dict[str, Any]:
        from backend.insights_sql import (
            WINDOW_SEC,
            aggregate_summary,
            build_facet_clause,
            build_top_users_sql,
            build_utilization_sql,
            row_to_utilization,
            window_bounds,
        )

        repo: PgRepo = app.state.repo  # type: ignore[assignment]
        if window not in WINDOW_SEC:
            raise HTTPException(422, f"invalid window: {window}")
        ws, we = window_bounds(window)
        facet_sql, facet_args, _ = build_facet_clause(category, group, tag, q, next_arg_idx=3)
        async with repo.pool.acquire() as c:
            db_rows = await c.fetch(build_utilization_sql(facet_sql), ws, we, *facet_args)
            top_user_rows = await c.fetch(build_top_users_sql(facet_sql), ws, we, *facet_args)
        rows_dicts = [dict(r) for r in db_rows]
        api_rows = [row_to_utilization(r, WINDOW_SEC[window]) for r in rows_dicts]
        summary_obj = aggregate_summary(rows_dicts, WINDOW_SEC[window])
        top_users = [
            {
                "user": r["user_name"],
                "session_sec": int(r["sess_sec"] or 0),
                "host_count": int(r["host_count"] or 0),
            }
            for r in top_user_rows
        ]
        return {
            "window": window,
            "window_start_ts": ws,
            "window_end_ts": we,
            "summary": summary_obj,
            "rows": api_rows,
            "top_users": top_users,
        }

    # ---- insights: weekly heatmap ----
    @app.get("/api/insights/heatmap")
    async def insights_heatmap(
        window: str = Query("7d"),
        category: list[str] | None = Query(None),  # noqa: B008
        group: list[str] | None = Query(None),  # noqa: B008
        tag: list[str] | None = Query(None),  # noqa: B008
        q: str | None = Query(None),
    ) -> dict[str, Any]:
        from backend.insights_sql import (
            WINDOW_SEC,
            build_facet_clause,
            build_heatmap_sql,
            heatmap_row_to_cell,
            window_bounds,
        )

        repo: PgRepo = app.state.repo  # type: ignore[assignment]
        if window not in WINDOW_SEC:
            raise HTTPException(422, f"invalid window: {window}")
        ws, we = window_bounds(window)
        # 中控机本地时区(systemd 容器里通常是 Asia/Shanghai)
        tz = os.environ.get("DUT_PULSE_TZ", "Asia/Shanghai")
        facet_sql, facet_args, _ = build_facet_clause(category, group, tag, q, next_arg_idx=4)
        sql = build_heatmap_sql(facet_sql)
        async with repo.pool.acquire() as c:
            db_rows = await c.fetch(sql, ws, we, tz, *facet_args)
        cells = [heatmap_row_to_cell(dict(r)) for r in db_rows]
        return {
            "window": window,
            "window_start_ts": ws,
            "window_end_ts": we,
            "tz": tz,
            "cells": cells,
        }

    # ---- insights: daily series (趋势 + 日历热力 共用) ----
    @app.get("/api/insights/daily")
    async def insights_daily(
        window: str = Query("30d"),
        category: list[str] | None = Query(None),  # noqa: B008
        group: list[str] | None = Query(None),  # noqa: B008
        tag: list[str] | None = Query(None),  # noqa: B008
        q: str | None = Query(None),
    ) -> dict[str, Any]:
        from backend.insights_sql import (
            WINDOW_SEC,
            build_daily_sql,
            build_facet_clause,
            daily_row_to_point,
            window_bounds,
        )

        repo: PgRepo = app.state.repo  # type: ignore[assignment]
        if window not in WINDOW_SEC:
            raise HTTPException(422, f"invalid window: {window}")
        ws, we = window_bounds(window)
        tz = os.environ.get("DUT_PULSE_TZ", "Asia/Shanghai")
        facet_sql, facet_args, _ = build_facet_clause(category, group, tag, q, next_arg_idx=4)
        sql = build_daily_sql(facet_sql)
        async with repo.pool.acquire() as c:
            db_rows = await c.fetch(sql, ws, we, tz, *facet_args)
        days = [daily_row_to_point(dict(r)) for r in db_rows]
        return {
            "window": window,
            "window_start_ts": ws,
            "window_end_ts": we,
            "tz": tz,
            "days": days,
        }

    # ---- insights: report markdown ----
    @app.get("/api/insights/report")
    async def insights_report(
        window: str = Query("7d"),
        category: list[str] | None = Query(None),  # noqa: B008
        group: list[str] | None = Query(None),  # noqa: B008
        tag: list[str] | None = Query(None),  # noqa: B008
        q: str | None = Query(None),
    ) -> dict[str, Any]:
        from backend.insights_sql import (
            WINDOW_SEC,
            aggregate_summary,
            build_daily_sql,
            build_facet_clause,
            build_heatmap_sql,
            build_top_users_sql,
            build_utilization_sql,
            daily_row_to_point,
            heatmap_row_to_cell,
            render_report_markdown,
            row_to_utilization,
            window_bounds,
        )

        repo: PgRepo = app.state.repo  # type: ignore[assignment]
        if window not in WINDOW_SEC:
            raise HTTPException(422, f"invalid window: {window}")
        ws, we = window_bounds(window)
        tz = os.environ.get("DUT_PULSE_TZ", "Asia/Shanghai")

        u_facet_sql, u_facet_args, _ = build_facet_clause(category, group, tag, q, next_arg_idx=3)
        h_facet_sql, h_facet_args, _ = build_facet_clause(category, group, tag, q, next_arg_idx=4)
        t_facet_sql, t_facet_args, _ = build_facet_clause(category, group, tag, q, next_arg_idx=3)
        d_facet_sql, d_facet_args, _ = build_facet_clause(category, group, tag, q, next_arg_idx=4)

        async with repo.pool.acquire() as c:
            util_rows = await c.fetch(build_utilization_sql(u_facet_sql), ws, we, *u_facet_args)
            heat_rows = await c.fetch(build_heatmap_sql(h_facet_sql), ws, we, tz, *h_facet_args)
            top_user_rows = await c.fetch(build_top_users_sql(t_facet_sql), ws, we, *t_facet_args)
            daily_rows = await c.fetch(build_daily_sql(d_facet_sql), ws, we, tz, *d_facet_args)

        rows_dicts = [dict(r) for r in util_rows]
        api_rows = [row_to_utilization(r, WINDOW_SEC[window]) for r in rows_dicts]
        summary_obj = aggregate_summary(rows_dicts, WINDOW_SEC[window])
        cells = [heatmap_row_to_cell(dict(r)) for r in heat_rows]
        top_users = [dict(r) for r in top_user_rows]
        daily_points = [daily_row_to_point(dict(r)) for r in daily_rows]

        md = render_report_markdown(
            window=window,
            window_start_ts=ws,
            window_end_ts=we,
            summary=summary_obj,
            rows=api_rows,
            heatmap_cells=cells,
            top_users=top_users,
            tz=tz,
            daily=daily_points,
        )
        return {
            "window": window,
            "generated_ts": int(time.time()),
            "tz": tz,
            "markdown": md,
        }

    # ---- settings ----
    @app.get("/api/settings")
    async def get_settings() -> dict[str, Any]:
        repo: PgRepo = app.state.repo  # type: ignore[assignment]
        return await repo.get_all_settings()

    @app.patch("/api/settings")
    async def patch_settings(patch: dict[str, Any]) -> dict[str, Any]:
        repo: PgRepo = app.state.repo  # type: ignore[assignment]
        try:
            return await repo.update_settings(patch)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None

    # ---- sample now: 优先入 scheduler priority queue;无 scheduler 时同步采一次 ----
    @app.post("/api/hosts/{host_id}/sample-now")
    async def sample_now(host_id: int) -> dict[str, Any]:
        repo: PgRepo = app.state.repo  # type: ignore[assignment]
        host = await repo.get_host(host_id)
        if host is None:
            raise HTTPException(404, "host not found")

        sched = getattr(app.state, "scheduler", None)
        if sched is not None:
            res = await sched.sample_now(host_id)
            if res is None:
                raise HTTPException(404, "host not found")
            return {
                "queued": False,
                "host_id": res.host_id,
                "state": res.state,
                "stale": res.stale,
                "sample_id": res.sample_id,
                "error": res.error,
                "reasons": res.reasons,
            }

        # 无 scheduler(DUT_PULSE_SCHED=0):同步采一次,便于本地起 read-only 也能 trigger。
        from backend.collector import sample_one
        from backend.ssh_runner import AsyncSshExecutor

        cfg = await repo.get_all_settings()
        executor = AsyncSshExecutor()
        try:
            res = await sample_one(host, executor, repo, cfg)
        finally:
            close = getattr(executor, "close", None)
            if close is not None:
                try:
                    await close()
                except Exception:  # noqa: BLE001
                    log.exception("sample_now executor close error")
        return {
            "queued": False,
            "host_id": res.host_id,
            "state": res.state,
            "stale": res.stale,
            "sample_id": res.sample_id,
            "error": res.error,
            "reasons": res.reasons,
        }

    # ---- static frontend (production) ----
    # dist/index.html 在 → 挂 SPA fallback。SPA catch-all 必须最末注册,否则吞 API 路由。
    from pathlib import Path as _Path

    if static_dir is not None:
        _static_dir = _Path(static_dir)
    else:
        _static_dir = _Path(__file__).resolve().parent.parent / "frontend" / "dist"
    _index_file = _static_dir / "index.html"
    if _index_file.exists():
        from fastapi.responses import FileResponse
        from fastapi.staticfiles import StaticFiles
        from starlette.exceptions import HTTPException as _StarletteHTTPException

        _assets = _static_dir / "assets"
        if _assets.exists():
            app.mount("/assets", StaticFiles(directory=str(_assets)), name="assets")
        app.mount(
            "/_static",
            StaticFiles(directory=str(_static_dir)),
            name="static_root",
        )

        @app.get("/favicon.svg", include_in_schema=False)
        async def _favicon() -> FileResponse:
            fav = _static_dir / "favicon.svg"
            if fav.exists():
                return FileResponse(str(fav), media_type="image/svg+xml")
            return FileResponse(str(_index_file))

        @app.get("/{full_path:path}", include_in_schema=False)
        async def _spa_fallback(full_path: str) -> FileResponse:
            if full_path.startswith(("api/", "health")):
                raise _StarletteHTTPException(status_code=404, detail="Not Found")
            return FileResponse(str(_index_file), media_type="text/html")

        log.info("mounted SPA frontend at / (dir=%s)", _static_dir)
    else:
        log.info("frontend dist not found at %s — static mount skipped", _static_dir)

    return app


# 模块级实例: DUT_PULSE_DSN 必须设置为 postgres://...
_DSN = os.environ.get("DUT_PULSE_DSN", "")
if _DSN:
    app = create_app(_DSN)
else:
    # 无 DSN 时给一个占位 app,/health 返回 503,让运维看到清晰错误。
    app = FastAPI(title="DUT Pulse - missing DSN")

    @app.get("/health")
    async def _health_missing() -> JSONResponse:
        return JSONResponse({"ok": False, "error": "DUT_PULSE_DSN not set"}, status_code=503)
