"""SQL builders + Markdown render for /api/insights/* endpoints.

纯函数模块,不依赖 asyncpg。SQL 直接基于 samples / sessions / boots,
不依赖 continuous aggregate(YAGNI;47 台×30d 现算亚秒级)。

口径口径口径(spec 同步):
- 利用率分母 = 在线时长(state ∈ {BUSY,OCCUPIED,IDLE_R,FREE});UNREACH/AUTHFAIL 不计入
- online_pct 分母 = 窗口实际秒数(暴露数据质量)
- 把 sample 数转秒数靠 sample_interval_sec 线性放大,但 ratio 同除时此常数自动消掉
  → 我们只展示 ratio,绝对秒数仅在 top_user 维度展示(粗糙够用)
"""

from __future__ import annotations

import time
from typing import Any

# 窗口名 → 秒数
WINDOW_SEC: dict[str, int] = {
    "24h": 24 * 3600,
    "7d": 7 * 86400,
    "30d": 30 * 86400,
}

# 4 级色阶用的 ASCII 块(报告用)
HEAT_BLOCKS: list[str] = ["░", "▒", "▓", "█"]


def window_bounds(window: str, now_ts: int | None = None) -> tuple[int, int]:
    if window not in WINDOW_SEC:
        raise ValueError(f"unknown window: {window}")
    if now_ts is None:
        now_ts = int(time.time())
    return now_ts - WINDOW_SEC[window], now_ts


def build_facet_clause(
    category: list[str] | str | None,
    group: list[str] | str | None,
    tag: list[str] | str | None,
    q: str | None,
    *,
    next_arg_idx: int,
    host_alias: str = "h",
) -> tuple[str, list[Any], int]:
    """生成 hosts facet WHERE 片段(只过滤 hosts 表字段)。

    入参支持多值(list)和单值(str)— 与 hosts list 端点行为对齐:
      - category: 多值时 ``category IN (...)``,语义"任一匹配"
      - group: 同 category
      - tag: 多值时多个 tag 视为 AND(主机 tags 包含所有给定 tag,沿用 hosts list 行为)
      - q: 仅单值,hostname/ssh_target ILIKE

    返回:
      sql_fragment: " AND <expr> AND <expr>..." (空时返回 "")
      args: 对应 placeholder 的值列表
      next_arg_idx: 已用完后下一个可用 $ 编号
    """
    parts: list[str] = []
    args: list[Any] = []
    i = next_arg_idx

    cats = _to_list(category)
    if cats:
        # category = ANY($i::text[])  对单值/多值都自然
        parts.append(f"{host_alias}.category = ANY(${i}::text[])")
        args.append(cats)
        i += 1

    grps = _to_list(group)
    if grps:
        parts.append(f"{host_alias}.group_name = ANY(${i}::text[])")
        args.append(grps)
        i += 1

    tags = _to_list(tag)
    if tags:
        # tags @> jsonb 数组包含 — 多 tag 视为 AND(主机必须同时拥有所有给定 tag)
        import json as _json

        parts.append(f"{host_alias}.tags @> ${i}::jsonb")
        args.append(_json.dumps(tags))
        i += 1

    if q:
        parts.append(
            f"({host_alias}.hostname ILIKE ${i} OR {host_alias}.ssh_target ILIKE ${i + 1})"
        )
        args.extend([f"%{q}%", f"%{q}%"])
        i += 2
    if not parts:
        return "", args, i
    return " AND " + " AND ".join(parts), args, i


def _to_list(v: list[str] | str | None) -> list[str]:
    if v is None:
        return []
    if isinstance(v, list):
        return [s for s in v if s]
    return [v] if v else []


def build_utilization_sql(
    facet_sql: str,
) -> str:
    """utilization 主查询。

    占位约定(顺序由调用方拼接):
      $1 = window_start (BIGINT epoch sec)
      $2 = window_end   (BIGINT epoch sec)
      $3..$N = facet args (按 build_facet_clause 顺序追加)
    """
    return f"""
WITH wh AS (
  SELECT id, hostname, category, group_name, tags
  FROM hosts h
  WHERE h.enabled = TRUE{facet_sql}
),
sample_agg AS (
  SELECT host_id,
         COUNT(*) FILTER (WHERE state = 'BUSY')                                AS busy_n,
         COUNT(*) FILTER (WHERE state = 'OCCUPIED')                            AS occ_n,
         COUNT(*) FILTER (WHERE state = 'IDLE_R')                              AS idle_r_n,
         COUNT(*) FILTER (WHERE state = 'FREE')                                AS free_n,
         COUNT(*) FILTER (WHERE state IN ('BUSY','OCCUPIED','IDLE_R','FREE'))  AS online_n,
         COUNT(*)                                                              AS total_n
  FROM samples
  WHERE host_id IN (SELECT id FROM wh)
    AND ts >= $1 AND ts < $2
  GROUP BY host_id
),
sess_agg AS (
  SELECT host_id, COUNT(DISTINCT "user") AS users_uniq
  FROM sessions
  WHERE host_id IN (SELECT id FROM wh)
    AND login_ts >= $1 AND login_ts < $2
  GROUP BY host_id
),
top_user_agg AS (
  SELECT DISTINCT ON (host_id)
         host_id, "user" AS top_user,
         SUM(LEAST(COALESCE(logout_ts, $2), $2) - GREATEST(login_ts, $1)) AS sess_sec
  FROM sessions
  WHERE host_id IN (SELECT id FROM wh)
    AND login_ts < $2 AND COALESCE(logout_ts, $2) > $1
  GROUP BY host_id, "user"
  ORDER BY host_id, sess_sec DESC NULLS LAST
),
boot_agg AS (
  SELECT host_id, COUNT(*) AS reboots
  FROM boots
  WHERE host_id IN (SELECT id FROM wh)
    AND boot_ts >= $1 AND boot_ts < $2
  GROUP BY host_id
)
SELECT wh.id              AS host_id,
       wh.hostname        AS hostname,
       wh.category        AS category,
       wh.group_name      AS group_name,
       wh.tags            AS tags,
       COALESCE(sa.busy_n, 0)     AS busy_n,
       COALESCE(sa.occ_n, 0)      AS occ_n,
       COALESCE(sa.idle_r_n, 0)   AS idle_r_n,
       COALESCE(sa.free_n, 0)     AS free_n,
       COALESCE(sa.online_n, 0)   AS online_n,
       COALESCE(sa.total_n, 0)    AS total_n,
       COALESCE(se.users_uniq, 0) AS users_uniq,
       COALESCE(ba.reboots, 0)    AS reboots,
       tu.top_user                AS top_user,
       tu.sess_sec                AS top_user_sec
FROM wh
LEFT JOIN sample_agg   sa ON sa.host_id = wh.id
LEFT JOIN sess_agg     se ON se.host_id = wh.id
LEFT JOIN top_user_agg tu ON tu.host_id = wh.id
LEFT JOIN boot_agg     ba ON ba.host_id = wh.id
ORDER BY wh.hostname
"""


def row_to_utilization(row: dict[str, Any], window_sec: int) -> dict[str, Any]:
    """row → API row。online_n=0 → 比例字段全为 None。"""
    online_n = int(row.get("online_n") or 0)
    total_n = int(row.get("total_n") or 0)
    busy_n = int(row.get("busy_n") or 0)
    occ_n = int(row.get("occ_n") or 0)
    idle_r_n = int(row.get("idle_r_n") or 0)

    if online_n > 0:
        busy_pct: float | None = round(busy_n * 100.0 / online_n, 1)
        occupancy_pct: float | None = round((busy_n + occ_n) * 100.0 / online_n, 1)
        # waste = OCCUPIED + IDLE_R(占着却没干活)
        waste_pct: float | None = round((occ_n + idle_r_n) * 100.0 / online_n, 1)
    else:
        busy_pct = occupancy_pct = waste_pct = None

    # online_pct 分母 = 窗口理论 sample 数 ≈ total_n(只要采样运行起来,total_n 就≈ window/sample_interval)
    # 保险起见,如果 total_n=0,直接 0;否则 online/total。
    online_pct: float | None
    if total_n > 0:
        online_pct = round(online_n * 100.0 / total_n, 1)
    else:
        online_pct = 0.0

    tags_v = row.get("tags")
    if isinstance(tags_v, str):
        import json as _json

        try:
            tags_v = _json.loads(tags_v)
        except (TypeError, ValueError):
            tags_v = []
    elif tags_v is None:
        tags_v = []

    return {
        "host_id": int(row["host_id"]),
        "hostname": row["hostname"],
        "category": row.get("category"),
        "group": row.get("group_name"),
        "tags": tags_v,
        "busy_pct": busy_pct,
        "occupancy_pct": occupancy_pct,
        "waste_pct": waste_pct,
        "online_pct": online_pct,
        "users_uniq": int(row.get("users_uniq") or 0),
        "reboots": int(row.get("reboots") or 0),
        "top_user": row.get("top_user"),
        "top_user_session_sec": int(row.get("top_user_sec") or 0)
        if row.get("top_user_sec") is not None
        else 0,
    }


def aggregate_summary(rows: list[dict[str, Any]], window_sec: int) -> dict[str, Any]:
    """全池摘要:加权平均(以各机 online_n 为权重)。"""
    total_busy = total_occ = total_idle_r = total_online = total_total = 0
    for r in rows:
        total_busy += int(r.get("busy_n") or 0)
        total_occ += int(r.get("occ_n") or 0)
        total_idle_r += int(r.get("idle_r_n") or 0)
        total_online += int(r.get("online_n") or 0)
        total_total += int(r.get("total_n") or 0)
    if total_online > 0:
        busy_pct: float | None = round(total_busy * 100.0 / total_online, 1)
        occupancy_pct: float | None = round(
            (total_busy + total_occ) * 100.0 / total_online, 1
        )
        waste_pct: float | None = round(
            (total_occ + total_idle_r) * 100.0 / total_online, 1
        )
    else:
        busy_pct = occupancy_pct = waste_pct = None
    online_pct: float | None
    if total_total > 0:
        online_pct = round(total_online * 100.0 / total_total, 1)
    else:
        online_pct = 0.0
    return {
        "host_count": len(rows),
        "busy_pct": busy_pct,
        "occupancy_pct": occupancy_pct,
        "waste_pct": waste_pct,
        "online_pct": online_pct,
    }


def build_heatmap_sql(facet_sql: str) -> str:
    """heatmap 查询。

    占位约定:
      $1 = window_start
      $2 = window_end
      $3 = tz string (如 'Asia/Shanghai')
      $4..$N = facet args
    """
    return f"""
SELECT
  EXTRACT(ISODOW FROM (TO_TIMESTAMP(s.ts) AT TIME ZONE $3))::int AS dow,
  EXTRACT(HOUR   FROM (TO_TIMESTAMP(s.ts) AT TIME ZONE $3))::int AS hour,
  COUNT(*) FILTER (WHERE s.state IN ('BUSY','OCCUPIED'))                       AS occ_n,
  COUNT(*) FILTER (WHERE s.state IN ('BUSY','OCCUPIED','IDLE_R','FREE'))       AS online_n,
  COUNT(*)                                                                     AS total_n
FROM samples s
JOIN hosts h ON h.id = s.host_id
WHERE h.enabled = TRUE
  AND s.ts >= $1 AND s.ts < $2{facet_sql}
GROUP BY dow, hour
ORDER BY dow, hour
"""


def heatmap_row_to_cell(row: dict[str, Any]) -> dict[str, Any]:
    online_n = int(row.get("online_n") or 0)
    occ_n = int(row.get("occ_n") or 0)
    occupancy_pct: float | None
    if online_n > 0:
        occupancy_pct = round(occ_n * 100.0 / online_n, 1)
    else:
        occupancy_pct = None
    return {
        "dow": int(row["dow"]),
        "hour": int(row["hour"]),
        "occupancy_pct": occupancy_pct,
        "sample_count": int(row.get("total_n") or 0),
    }


def build_daily_sql(facet_sql: str) -> str:
    """按本地时区切日聚合 — 喂趋势折线 / 日历热力图。

    占位约定:
      $1 = window_start
      $2 = window_end
      $3 = tz string
      $4..$N = facet args
    """
    return f"""
SELECT
  TO_CHAR(TO_TIMESTAMP(s.ts) AT TIME ZONE $3, 'YYYY-MM-DD')                  AS date_local,
  COUNT(*) FILTER (WHERE s.state = 'BUSY')                                    AS busy_n,
  COUNT(*) FILTER (WHERE s.state = 'OCCUPIED')                                AS occ_n,
  COUNT(*) FILTER (WHERE s.state = 'IDLE_R')                                  AS idle_r_n,
  COUNT(*) FILTER (WHERE s.state = 'FREE')                                    AS free_n,
  COUNT(*) FILTER (WHERE s.state IN ('BUSY','OCCUPIED','IDLE_R','FREE'))      AS online_n,
  COUNT(*)                                                                    AS total_n
FROM samples s
JOIN hosts h ON h.id = s.host_id
WHERE h.enabled = TRUE
  AND s.ts >= $1 AND s.ts < $2{facet_sql}
GROUP BY date_local
ORDER BY date_local
"""


def daily_row_to_point(row: dict[str, Any]) -> dict[str, Any]:
    online_n = int(row.get("online_n") or 0)
    total_n = int(row.get("total_n") or 0)
    busy_n = int(row.get("busy_n") or 0)
    occ_n = int(row.get("occ_n") or 0)
    idle_r_n = int(row.get("idle_r_n") or 0)
    if online_n > 0:
        busy_pct: float | None = round(busy_n * 100.0 / online_n, 1)
        occupancy_pct: float | None = round((busy_n + occ_n) * 100.0 / online_n, 1)
        waste_pct: float | None = round((occ_n + idle_r_n) * 100.0 / online_n, 1)
    else:
        busy_pct = occupancy_pct = waste_pct = None
    online_pct: float | None
    if total_n > 0:
        online_pct = round(online_n * 100.0 / total_n, 1)
    else:
        online_pct = 0.0
    return {
        "date": row["date_local"],
        "busy_pct": busy_pct,
        "occupancy_pct": occupancy_pct,
        "waste_pct": waste_pct,
        "online_pct": online_pct,
        "sample_count": total_n,
    }


def build_top_users_sql(facet_sql: str) -> str:
    """周报第 6 节用:全池窗口内 user 累计 session 时长 + 跨主机数。

    占位约定:
      $1 = window_start
      $2 = window_end
      $3..$N = facet args
    """
    return f"""
WITH wh AS (
  SELECT id FROM hosts h
  WHERE h.enabled = TRUE{facet_sql}
)
SELECT "user" AS user_name,
       SUM(LEAST(COALESCE(logout_ts, $2), $2) - GREATEST(login_ts, $1)) AS sess_sec,
       COUNT(DISTINCT host_id)                                          AS host_count
FROM sessions
WHERE host_id IN (SELECT id FROM wh)
  AND login_ts < $2 AND COALESCE(logout_ts, $2) > $1
GROUP BY "user"
ORDER BY sess_sec DESC NULLS LAST
LIMIT 5
"""


def _fmt_pct(v: float | None) -> str:
    return "—" if v is None else f"{v:.1f}%"


def _fmt_secs(s: int | None) -> str:
    if s is None or s <= 0:
        return "—"
    h, rem = divmod(int(s), 3600)
    m = rem // 60
    if h > 0:
        return f"{h}h {m}m"
    return f"{m}m"


def render_report_markdown(
    *,
    window: str,
    window_start_ts: int,
    window_end_ts: int,
    summary: dict[str, Any],
    rows: list[dict[str, Any]],
    heatmap_cells: list[dict[str, Any]],
    top_users: list[dict[str, Any]],
    tz: str,
    daily: list[dict[str, Any]] | None = None,
) -> str:
    from datetime import UTC, datetime

    def _fmt_ts(ts: int) -> str:
        # 展示用本地时间(简化:用 UTC offset 不重要,Markdown 文本而已)
        try:
            return datetime.fromtimestamp(ts, tz=UTC).strftime("%Y-%m-%d")
        except Exception:  # noqa: BLE001
            return str(ts)

    lines: list[str] = []
    lines.append(f"# DUT Pulse 周报 · {_fmt_ts(window_start_ts)} → {_fmt_ts(window_end_ts)}")
    lines.append("")
    lines.append(f"窗口: `{window}` · 时区: `{tz}`")
    lines.append("")

    # Section 1: 摘要
    lines.append("## 全池摘要")
    lines.append(f"- 主机数: **{summary.get('host_count', 0)}**")
    lines.append(f"- 在线率: **{_fmt_pct(summary.get('online_pct'))}**")
    lines.append(
        f"- 占用: **{_fmt_pct(summary.get('busy_pct'))}**  ·  "
        f"占用率: **{_fmt_pct(summary.get('occupancy_pct'))}**  ·  "
        f"闲置浪费: **{_fmt_pct(summary.get('waste_pct'))}**"
    )
    lines.append("")

    # Section 1.5: 趋势(若有 daily 数据)
    if daily:
        occ = [d["occupancy_pct"] for d in daily if d.get("occupancy_pct") is not None]
        lines.append("## 趋势")
        if occ:
            avg = sum(occ) / len(occ)
            peak = max(occ)
            peak_day = next(d["date"] for d in daily if d.get("occupancy_pct") == peak)
            first_v = daily[0].get("occupancy_pct")
            last_v = daily[-1].get("occupancy_pct")
            delta = (
                None
                if first_v is None or last_v is None
                else last_v - first_v
            )
            lines.append(
                f"- 起止: **{_fmt_pct(first_v)}** → **{_fmt_pct(last_v)}**  ·  "
                f"变化: **{('+' if delta is not None and delta >= 0 else '') + (f'{delta:.1f}pp' if delta is not None else '—')}**"
            )
            lines.append(
                f"- 区间均值: **{avg:.1f}%**  ·  峰值: **{peak:.1f}%** ({peak_day})"
            )
        else:
            lines.append("(无日聚合数据)")
        lines.append("")

    if not rows:
        lines.append("(窗口内没有可用主机)")
        return "\n".join(lines) + "\n"

    # Section 2: Top5 最忙
    busy_sorted = sorted(
        [r for r in rows if r.get("busy_pct") is not None],
        key=lambda r: r["busy_pct"],
        reverse=True,
    )[:5]
    lines.append("## Top 5 最忙")
    lines.append("| # | 主机 | 占用 | 占用率 | 浪费 | 主要使用者 |")
    lines.append("| - | --- | ---: | ---: | ---: | --- |")
    for i, r in enumerate(busy_sorted, 1):
        lines.append(
            f"| {i} | {r['hostname']} | {_fmt_pct(r['busy_pct'])} | "
            f"{_fmt_pct(r['occupancy_pct'])} | {_fmt_pct(r['waste_pct'])} | "
            f"{r.get('top_user') or '—'} |"
        )
    lines.append("")

    # Section 3: Top5 最闲(且在线 ≥50%)
    free_sorted = sorted(
        [
            r
            for r in rows
            if r.get("busy_pct") is not None and (r.get("online_pct") or 0) >= 50.0
        ],
        key=lambda r: r["busy_pct"],
    )[:5]
    lines.append("## Top 5 最闲(可释放候选)")
    if not free_sorted:
        lines.append("(无)")
    else:
        lines.append("| # | 主机 | 占用 | 占用率 | 在线 |")
        lines.append("| - | --- | ---: | ---: | ---: |")
        for i, r in enumerate(free_sorted, 1):
            lines.append(
                f"| {i} | {r['hostname']} | {_fmt_pct(r['busy_pct'])} | "
                f"{_fmt_pct(r['occupancy_pct'])} | {_fmt_pct(r['online_pct'])} |"
            )
    lines.append("")

    # Section 4: Top5 失联/拒登
    offline_sorted = sorted(
        rows,
        key=lambda r: (100.0 - (r.get("online_pct") or 0.0)),
        reverse=True,
    )
    offline_top = [r for r in offline_sorted if (r.get("online_pct") or 0.0) < 100.0][:5]
    lines.append("## Top 5 失联/低在线")
    if not offline_top:
        lines.append("(全员 100% 在线)")
    else:
        lines.append("| # | 主机 | 在线 |")
        lines.append("| - | --- | ---: |")
        for i, r in enumerate(offline_top, 1):
            lines.append(f"| {i} | {r['hostname']} | {_fmt_pct(r['online_pct'])} |")
    lines.append("")

    # Section 5: Top5 重度使用者
    lines.append("## Top 5 重度使用者")
    if not top_users:
        lines.append("(无)")
    else:
        lines.append("| # | 用户 | 累计 session | 跨主机数 |")
        lines.append("| - | --- | ---: | ---: |")
        for i, u in enumerate(top_users, 1):
            lines.append(
                f"| {i} | {u.get('user_name') or '—'} | "
                f"{_fmt_secs(int(u.get('sess_sec') or 0))} | "
                f"{int(u.get('host_count') or 0)} |"
            )
    lines.append("")

    # Section 6: 时段热力 ASCII 简版
    lines.append("## 时段热力(占用率)")
    lines.append("```")
    grid: dict[tuple[int, int], float | None] = {}
    for c in heatmap_cells:
        grid[(c["dow"], c["hour"])] = c.get("occupancy_pct")
    dow_names = ["", "周一", "周二", "周三", "周四", "周五", "周六", "周日"]
    header = "       " + " ".join(f"{h:02d}" for h in range(0, 24, 2))
    lines.append(header)
    for dow in range(1, 8):
        row_chars: list[str] = []
        for h in range(0, 24, 2):
            v = grid.get((dow, h))
            if v is None:
                row_chars.append("  ")
            else:
                # 0..25 → ░, 25..50 → ▒, 50..75 → ▓, 75..100 → █
                idx = min(3, int(v // 25))
                row_chars.append(HEAT_BLOCKS[idx] * 2)
        lines.append(f"   {dow_names[dow]} " + " ".join(row_chars))
    lines.append("```")
    lines.append("")
    lines.append(f"图例: {HEAT_BLOCKS[0]}=0–25%  {HEAT_BLOCKS[1]}=25–50%  "
                 f"{HEAT_BLOCKS[2]}=50–75%  {HEAT_BLOCKS[3]}=75–100%")
    lines.append("")
    return "\n".join(lines) + "\n"
