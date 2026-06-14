"""insights_sql 纯函数测试 —— 不依赖 PG。"""

from __future__ import annotations

import pytest

from backend.insights_sql import (
    HEAT_BLOCKS,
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


def test_window_bounds_known_windows():
    for w in ("24h", "7d", "30d"):
        ws, we = window_bounds(w, now_ts=1_700_000_000)
        assert we - ws == WINDOW_SEC[w]
        assert we == 1_700_000_000


def test_window_bounds_unknown_raises():
    with pytest.raises(ValueError):
        window_bounds("90d")


def test_facet_clause_empty():
    sql, args, nxt = build_facet_clause(None, None, None, None, next_arg_idx=3)
    assert sql == ""
    assert args == []
    assert nxt == 3


def test_facet_clause_all_singletons():
    sql, args, nxt = build_facet_clause("c", "g", "t", "abc", next_arg_idx=3)
    assert "$3" in sql and "$4" in sql and "$5" in sql and "$6" in sql and "$7" in sql
    # 5 args: category-as-list, group-as-list, tag-as-jsonb-list, q-like, q-like
    assert len(args) == 5
    assert args[0] == ["c"]
    assert args[1] == ["g"]
    assert "[" in args[2] and "t" in args[2]
    assert args[3] == "%abc%"
    assert nxt == 8


def test_facet_clause_multi_values():
    sql, args, nxt = build_facet_clause(["c1", "c2"], ["g1"], ["t1", "t2"], None, next_arg_idx=1)
    assert "ANY($1::text[])" in sql
    assert "ANY($2::text[])" in sql
    assert "$3::jsonb" in sql
    assert args[0] == ["c1", "c2"]
    assert args[1] == ["g1"]
    # tag jsonb 是 JSON-encoded list-of-strings
    assert "t1" in args[2] and "t2" in args[2]
    assert nxt == 4


def test_facet_clause_mixed_empty_strings_filtered():
    # 空串 / None 不污染 SQL
    sql, args, nxt = build_facet_clause(["", None], None, [""], None, next_arg_idx=1)  # type: ignore[list-item]
    assert sql == ""
    assert args == []
    assert nxt == 1


def test_utilization_sql_has_required_ctes():
    sql = build_utilization_sql(facet_sql="")
    for token in ("WITH wh", "sample_agg", "sess_agg", "top_user_agg", "boot_agg", "$1", "$2"):
        assert token in sql


def test_row_to_utilization_zero_online():
    out = row_to_utilization(
        {
            "host_id": 1,
            "hostname": "h1",
            "category": None,
            "group_name": None,
            "tags": None,
            "busy_n": 0,
            "occ_n": 0,
            "idle_r_n": 0,
            "free_n": 0,
            "online_n": 0,
            "total_n": 0,
            "users_uniq": 0,
            "reboots": 0,
            "top_user": None,
            "top_user_sec": None,
        },
        WINDOW_SEC["7d"],
    )
    assert out["busy_pct"] is None
    assert out["occupancy_pct"] is None
    assert out["waste_pct"] is None
    assert out["online_pct"] == 0.0
    assert out["tags"] == []


def test_row_to_utilization_typical():
    # 100 个采样,40 BUSY / 30 OCC / 10 IDLE_R / 18 FREE / 2 UNREACH(=total-online)
    out = row_to_utilization(
        {
            "host_id": 5,
            "hostname": "h5",
            "category": "chip",
            "group_name": "sh",
            "tags": ["prod"],
            "busy_n": 40,
            "occ_n": 30,
            "idle_r_n": 10,
            "free_n": 18,
            "online_n": 98,
            "total_n": 100,
            "users_uniq": 3,
            "reboots": 1,
            "top_user": "alice",
            "top_user_sec": 12345,
        },
        WINDOW_SEC["7d"],
    )
    # 分母 98 在线
    assert out["busy_pct"] == round(40 * 100 / 98, 1)
    assert out["occupancy_pct"] == round(70 * 100 / 98, 1)
    assert out["waste_pct"] == round(40 * 100 / 98, 1)
    assert out["online_pct"] == 98.0
    assert out["users_uniq"] == 3
    assert out["top_user"] == "alice"


def test_aggregate_summary_weighted():
    rows = [
        {"busy_n": 50, "occ_n": 0, "idle_r_n": 0, "online_n": 100, "total_n": 100},
        {"busy_n": 0, "occ_n": 100, "idle_r_n": 0, "online_n": 100, "total_n": 100},
    ]
    s = aggregate_summary(rows, WINDOW_SEC["7d"])
    # 50/200=25, 150/200=75 (busy+occ), 100/200=50 (occ+idle_r)
    assert s["host_count"] == 2
    assert s["busy_pct"] == 25.0
    assert s["occupancy_pct"] == 75.0
    assert s["waste_pct"] == 50.0
    assert s["online_pct"] == 100.0


def test_heatmap_sql_uses_tz_param():
    sql = build_heatmap_sql(facet_sql="")
    assert "AT TIME ZONE $3" in sql
    assert "ISODOW" in sql
    assert "$1" in sql and "$2" in sql


def test_heatmap_row_to_cell():
    cell = heatmap_row_to_cell({"dow": 2, "hour": 14, "occ_n": 40, "online_n": 100, "total_n": 110})
    assert cell["dow"] == 2
    assert cell["hour"] == 14
    assert cell["occupancy_pct"] == 40.0
    assert cell["sample_count"] == 110

    cell0 = heatmap_row_to_cell({"dow": 7, "hour": 3, "occ_n": 0, "online_n": 0, "total_n": 5})
    assert cell0["occupancy_pct"] is None


def test_daily_sql_uses_tz_param():
    sql = build_daily_sql(facet_sql="")
    assert "AT TIME ZONE $3" in sql
    assert "date_local" in sql
    assert "$1" in sql and "$2" in sql
    assert "GROUP BY date_local" in sql


def test_daily_row_to_point_typical():
    pt = daily_row_to_point(
        {
            "date_local": "2026-06-07",
            "busy_n": 20,
            "occ_n": 30,
            "idle_r_n": 10,
            "free_n": 30,
            "online_n": 90,
            "total_n": 100,
        }
    )
    assert pt["date"] == "2026-06-07"
    assert pt["busy_pct"] == round(20 * 100 / 90, 1)
    assert pt["occupancy_pct"] == round(50 * 100 / 90, 1)
    assert pt["waste_pct"] == round(40 * 100 / 90, 1)
    assert pt["online_pct"] == 90.0
    assert pt["sample_count"] == 100


def test_daily_row_to_point_zero_online():
    pt = daily_row_to_point(
        {
            "date_local": "2026-06-08",
            "busy_n": 0,
            "occ_n": 0,
            "idle_r_n": 0,
            "free_n": 0,
            "online_n": 0,
            "total_n": 5,
        }
    )
    assert pt["busy_pct"] is None
    assert pt["occupancy_pct"] is None
    assert pt["waste_pct"] is None
    assert pt["online_pct"] == 0.0


def test_top_users_sql_has_limit_5():
    sql = build_top_users_sql(facet_sql="")
    assert "LIMIT 5" in sql
    assert '"user"' in sql


def test_render_report_markdown_sections():
    rows = [
        {
            "host_id": 1,
            "hostname": "h1",
            "category": None,
            "group": None,
            "tags": [],
            "busy_pct": 90.0,
            "occupancy_pct": 95.0,
            "waste_pct": 5.0,
            "online_pct": 100.0,
            "users_uniq": 2,
            "reboots": 0,
            "top_user": "alice",
            "top_user_session_sec": 7200,
        },
        {
            "host_id": 2,
            "hostname": "h2",
            "category": None,
            "group": None,
            "tags": [],
            "busy_pct": 5.0,
            "occupancy_pct": 8.0,
            "waste_pct": 3.0,
            "online_pct": 80.0,
            "users_uniq": 1,
            "reboots": 0,
            "top_user": "bob",
            "top_user_session_sec": 60,
        },
    ]
    summary = {
        "host_count": 2,
        "busy_pct": 47.5,
        "occupancy_pct": 51.5,
        "waste_pct": 4.0,
        "online_pct": 90.0,
    }
    cells = [
        {"dow": 1, "hour": 0, "occupancy_pct": 10.0, "sample_count": 100},
        {"dow": 1, "hour": 14, "occupancy_pct": 80.0, "sample_count": 100},
    ]
    top_users = [
        {"user_name": "alice", "sess_sec": 7200, "host_count": 1},
    ]
    md = render_report_markdown(
        window="7d",
        window_start_ts=1_717_000_000,
        window_end_ts=1_717_604_800,
        summary=summary,
        rows=rows,
        heatmap_cells=cells,
        top_users=top_users,
        tz="Asia/Shanghai",
    )
    for must_have in (
        "# DUT Pulse 周报",
        "## 全池摘要",
        "## Top 5 最忙",
        "h1",
        "## Top 5 最闲",
        "## Top 5 失联",
        "## Top 5 重度使用者",
        "alice",
        "## 时段热力",
        HEAT_BLOCKS[0],
    ):
        assert must_have in md, f"missing {must_have!r}"


def test_render_report_markdown_with_daily_trend():
    daily = [
        {
            "date": "2026-06-01",
            "occupancy_pct": 30.0,
            "busy_pct": 10,
            "waste_pct": 20,
            "online_pct": 95,
            "sample_count": 100,
        },
        {
            "date": "2026-06-02",
            "occupancy_pct": 50.0,
            "busy_pct": 20,
            "waste_pct": 30,
            "online_pct": 95,
            "sample_count": 100,
        },
        {
            "date": "2026-06-03",
            "occupancy_pct": 60.0,
            "busy_pct": 25,
            "waste_pct": 35,
            "online_pct": 95,
            "sample_count": 100,
        },
    ]
    md = render_report_markdown(
        window="7d",
        window_start_ts=0,
        window_end_ts=86400,
        summary={
            "host_count": 1,
            "busy_pct": 18.3,
            "occupancy_pct": 46.7,
            "waste_pct": 28.3,
            "online_pct": 95.0,
        },
        rows=[
            {
                "host_id": 1,
                "hostname": "h1",
                "category": None,
                "group": None,
                "tags": [],
                "busy_pct": 18.3,
                "occupancy_pct": 46.7,
                "waste_pct": 28.3,
                "online_pct": 95.0,
                "users_uniq": 1,
                "reboots": 0,
                "top_user": "alice",
                "top_user_session_sec": 60,
            }
        ],
        heatmap_cells=[],
        top_users=[],
        tz="UTC",
        daily=daily,
    )
    assert "## 趋势" in md
    # 起止占用率
    assert "30.0%" in md and "60.0%" in md
    # 峰值日期
    assert "2026-06-03" in md
    # 变化标注 +30.0pp
    assert "+30.0pp" in md


def test_render_report_markdown_empty_rows():
    md = render_report_markdown(
        window="7d",
        window_start_ts=0,
        window_end_ts=86400,
        summary={
            "host_count": 0,
            "busy_pct": None,
            "occupancy_pct": None,
            "waste_pct": None,
            "online_pct": 0.0,
        },
        rows=[],
        heatmap_cells=[],
        top_users=[],
        tz="UTC",
    )
    assert "DUT Pulse 周报" in md
    assert "没有可用主机" in md
