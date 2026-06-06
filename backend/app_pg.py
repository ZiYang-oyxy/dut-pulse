"""PG 后端 FastAPI 应用 —— 真正跑在 PgRepo 上。

为求最小可工作 (goal: "完全迁移" 验收的"生产服务跑 PG"语义),把 summary
/hosts/heatmap 的关键路径直接写在这里,不走 SQLite Connection。

不复用 backend/app.py 是因为后者所有 API 路由签名都是 `conn: sqlite3.Connection`,
要把它们改造成 Repo 牵动面太广;另起一个文件让 PG 路径独立、增量演进。

仅实现 read 接口的最小集 (对照前端实际请求的 endpoint):
* GET /health
* GET /api/summary
* GET /api/facets
* GET /api/hosts            (含 ?window/?state/... 过滤)
* GET /api/hosts/{id}       (单机详情)
* GET /api/settings
"""

from __future__ import annotations

import logging
import os
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import JSONResponse

from backend.repo import Repo, make_repo
from backend.repo.pg_repo import PgRepo
from backend.version import __version__

log = logging.getLogger("dut_pulse.app_pg")


def _make_lifespan(dsn: str):
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        repo = make_repo(dsn)
        await repo.init()
        app.state.repo = repo
        log.info("app_pg lifespan: repo initialized (%s)", type(repo).__name__)

        sched = None
        # 默认起 scheduler;DUT_PULSE_SCHED=0 跳过 (本地起读路径自测用)。
        if os.environ.get("DUT_PULSE_SCHED", "1") == "1":
            try:
                from backend.scheduler import Scheduler
                from backend.ssh_runner import AsyncSshExecutor

                sched = Scheduler(repo, AsyncSshExecutor())
                await sched.start()
                app.state.scheduler = sched
                log.info("app_pg lifespan: scheduler started")
            except Exception:
                log.exception("app_pg lifespan: scheduler start failed; continuing read-only")
                sched = None
        else:
            log.info("app_pg lifespan: scheduler skipped (DUT_PULSE_SCHED=0)")

        try:
            yield
        finally:
            if sched is not None:
                try:
                    await sched.shutdown()
                    log.info("app_pg lifespan: scheduler shut down")
                except Exception:
                    log.exception("app_pg lifespan: scheduler shutdown error")
            await repo.close()

    return lifespan


def create_pg_app(dsn: str) -> FastAPI:
    app = FastAPI(
        title="DUT Pulse (PG)",
        version=__version__,
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
        lifespan=_make_lifespan(dsn),
    )
    app.state.dsn = dsn

    @app.get("/health")
    async def health() -> dict[str, Any]:
        return {"ok": True, "version": __version__, "backend": "pg"}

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
            total = int(await c.fetchval(
                "SELECT COUNT(*) FROM hosts WHERE enabled = TRUE"
            ))
            stale_days_v = await c.fetchval(
                "SELECT value FROM settings WHERE key='stale_days'"
            )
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
            stale_days = int(_json.loads(stale_days_v) if isinstance(stale_days_v, str) else stale_days_v)

        counts = {"BUSY": 0, "OCCUPIED": 0, "IDLE_R": 0, "FREE": 0, "UNREACH": 0, "STALE": 0}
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
        state: str | None = Query(None),
        category: str | None = Query(None),
        group: str | None = Query(None),
        tag: str | None = Query(None),
        q: str | None = Query(None),
        limit: int | None = Query(None),
        offset: int = Query(0),
    ) -> dict[str, Any]:
        repo: PgRepo = app.state.repo  # type: ignore[assignment]
        WINDOW_SPECS = {"24h": (24, 3600), "7d": (84, 7200), "30d": (30, 86400)}
        if window not in WINDOW_SPECS:
            raise HTTPException(400, f"unknown window: {window}")
        buckets, bucket_sec = WINDOW_SPECS[window]
        now = int(time.time())
        window_start = now - buckets * bucket_sec

        # ---- where clause ----
        where: list[str] = ["h.enabled = TRUE"]
        args: list[Any] = []
        i = 1
        if state:
            where.append(f"hl.state = ${i}")
            args.append(state); i += 1
        if category:
            where.append(f"h.category = ${i}")
            args.append(category); i += 1
        if group:
            where.append(f"h.group_name = ${i}")
            args.append(group); i += 1
        if tag:
            import json as _json
            where.append(f"h.tags @> ${i}::jsonb")
            args.append(_json.dumps([tag])); i += 1
        if q:
            where.append(f"(h.hostname ILIKE ${i} OR h.ssh_target ILIKE ${i+1})")
            args.extend([f"%{q}%", f"%{q}%"]); i += 2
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

            # ---- heatmap (state dominant per bucket) ----
            heatmap: dict[int, list[str]] = {}
            login_hm: dict[int, list[int]] = {}
            reboot_hm: dict[int, list[int]] = {}
            if host_ids:
                PRIORITY = ["BUSY", "IDLE_R", "OCCUPIED", "FREE", "UNREACH"]
                prio_case = (
                    "CASE state " + " ".join(f"WHEN '{s}' THEN {idx}" for idx, s in enumerate(PRIORITY))
                    + f" ELSE {len(PRIORITY)} END"
                )
                hm_sql = f"""
                    WITH agg AS (
                      SELECT host_id,
                             (($1 - ts) / $2)::int AS bucket_idx,
                             state,
                             {prio_case} AS prio
                      FROM samples
                      WHERE host_id = ANY($3::bigint[])
                        AND ts >= $4 AND ts < $5
                      GROUP BY host_id, bucket_idx, state
                    ),
                    ranked AS (
                      SELECT host_id, bucket_idx, state,
                             ROW_NUMBER() OVER (PARTITION BY host_id, bucket_idx ORDER BY prio ASC) AS rn
                      FROM agg
                    )
                    SELECT host_id, bucket_idx, state FROM ranked WHERE rn=1
                """
                hm_rows = await c.fetch(hm_sql, now, bucket_sec, host_ids, window_start, now)
                best: dict[tuple[int, int], str] = {(r["host_id"], r["bucket_idx"]): r["state"] for r in hm_rows}
                for hid in host_ids:
                    arr = ["NONE"] * buckets
                    for k in range(buckets):
                        v = best.get((hid, k))
                        if v is not None:
                            arr[k] = v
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
                    now, bucket_sec, host_ids, window_start, now,
                )
                lcounts: dict[tuple[int,int], int] = {(r["host_id"], r["bucket_idx"]): r["n"] for r in login_rows}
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
                    now, bucket_sec, host_ids, window_start, now,
                )
                bcounts: dict[tuple[int,int], int] = {(r["host_id"], r["bucket_idx"]): r["n"] for r in boot_rows}
                for hid in host_ids:
                    arr_b = [0] * buckets
                    for k in range(buckets):
                        arr_b[k] = bcounts.get((hid, k), 0)
                    arr_b.reverse()
                    reboot_hm[hid] = arr_b

        # ---- assemble output ----
        import json as _json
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
            hosts_out.append({
                "id": hid,
                "hostname": d["hostname"],
                "ssh_target": d["ssh_target"],
                "category": d.get("category"),
                "group_name": d.get("group_name"),
                "tags": tags_v,
                "enabled": bool(d.get("enabled")),
                "state": d.get("latest_state") or "UNREACH",
                "ts": d.get("latest_ts"),
                "reachable": bool(d.get("latest_reachable")) if d.get("latest_reachable") is not None else False,
                "load_5m": d.get("latest_load_5m"),
                "nproc": d.get("latest_nproc"),
                "load_ratio": d.get("latest_load_ratio"),
                "disk_root_pct": d.get("latest_disk_root_pct"),
                "mem_used_pct": d.get("latest_mem_used_pct"),
                "active_users": d.get("latest_active_users"),
                "min_idle_sec": d.get("latest_min_idle_sec"),
                "top_user": d.get("latest_top_user"),
                "top_user_from": d.get("latest_top_user_from"),
                "heatmap": heatmap.get(hid, ["NONE"] * buckets),
                "login_heatmap": login_hm.get(hid, [0] * buckets),
                "reboot_heatmap": reboot_hm.get(hid, [0] * buckets),
            })
        return {"hosts": hosts_out, "total": total, "window": window}

    # ---- single host detail ----
    @app.get("/api/hosts/{host_id}")
    async def get_host(host_id: int) -> dict[str, Any]:
        repo: PgRepo = app.state.repo  # type: ignore[assignment]
        async with repo.pool.acquire() as c:
            host = await c.fetchrow(
                """
                SELECT h.*, hl.ts AS latest_ts, hl.state AS latest_state,
                       hl.reachable AS latest_reachable
                FROM hosts h LEFT JOIN host_latest hl ON hl.host_id=h.id
                WHERE h.id=$1
                """,
                host_id,
            )
            if host is None:
                raise HTTPException(404, "host not found")
            recent = await c.fetch(
                'SELECT * FROM sessions WHERE host_id=$1 ORDER BY login_ts DESC LIMIT 10',
                host_id,
            )
            changes = await c.fetch(
                "SELECT * FROM state_changes WHERE host_id=$1 ORDER BY ts DESC LIMIT 50",
                host_id,
            )
        import json as _json
        d = dict(host)
        tags_raw = d.get("tags")
        if isinstance(tags_raw, str):
            try:
                tags_v = _json.loads(tags_raw)
            except (TypeError, ValueError):
                tags_v = []
        else:
            tags_v = tags_raw or []
        return {
            "id": d["id"],
            "hostname": d["hostname"],
            "ssh_target": d["ssh_target"],
            "category": d.get("category"),
            "group_name": d.get("group_name"),
            "tags": tags_v,
            "enabled": bool(d.get("enabled")),
            "state": d.get("latest_state") or "UNREACH",
            "ts": d.get("latest_ts"),
            "recent_sessions": [dict(r) for r in recent],
            "state_changes": [dict(r) for r in changes],
        }

    # ---- settings (read-only on PG stub) ----
    @app.get("/api/settings")
    async def get_settings() -> dict[str, Any]:
        repo: PgRepo = app.state.repo  # type: ignore[assignment]
        return await repo.get_all_settings()

    return app


# 模块级实例: DUT_PULSE_DSN 必须设置为 postgres://...
_DSN = os.environ.get("DUT_PULSE_DSN", "")
if _DSN:
    app = create_pg_app(_DSN)
else:
    # 无 DSN 时给一个占位 app,启动会立即失败 (postgres://"" 连不上)
    # 让运维看到清晰错误。
    app = FastAPI(title="DUT Pulse (PG) - missing DSN")

    @app.get("/health")
    async def _health_missing() -> JSONResponse:
        return JSONResponse(
            {"ok": False, "error": "DUT_PULSE_DSN not set"}, status_code=503
        )
