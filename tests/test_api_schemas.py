"""API schemas — 形状校验,不测业务。"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from backend.api.schemas import (
    HostCurrent,
    HostDetail,
    HostInfo,
    HostKpi,
    HostListItem,
    HostListResponse,
    SessionItem,
    SettingsPatchBody,
    SummaryCounts,
    SummaryResponse,
    TimelineSegment,
)


def test_summary_response_matches_spec_5_1() -> None:
    obj = SummaryResponse(
        last_sample_ts=1748957123,
        counts=SummaryCounts(BUSY=3, OCCUPIED=7, IDLE_R=2, FREE=12, UNREACH=1, STALE=4),
        total=25,
    )
    j = obj.model_dump()
    assert set(j["counts"].keys()) == {"BUSY", "OCCUPIED", "IDLE_R", "FREE", "UNREACH", "STALE"}
    assert j["last_sample_ts"] == 1748957123
    assert j["total"] == 25


def test_summary_counts_default_zero() -> None:
    c = SummaryCounts()
    assert c.BUSY == 0 and c.STALE == 0


def test_host_list_item_has_current_and_heatmap() -> None:
    item = HostListItem(
        id=1,
        hostname="h",
        ssh_target="root@1.2.3.4",
        state="BUSY",
        stale=False,
        current=HostCurrent(load_ratio=0.12, active_users=2, min_idle_sec=540),
        heatmap=["FREE", "FREE", "BUSY"],
    )
    j = item.model_dump()
    assert j["current"]["load_ratio"] == 0.12
    assert j["heatmap"] == ["FREE", "FREE", "BUSY"]
    assert j["tags"] == []


def test_host_detail_has_top_level_keys() -> None:
    d = HostDetail(
        host=HostInfo(id=1, hostname="h", ssh_target="root@x", state="FREE"),
        kpi=HostKpi(),
        timeline=[TimelineSegment(ts=1000, state="FREE", duration_sec=600)],
        sessions=[
            SessionItem(user="root", login_ts=1000, logout_ts=None, duration_sec=60, alive=True)
        ],
    )
    j = d.model_dump()
    assert set(j.keys()) == {"host", "kpi", "reasons", "timeline", "sessions"}
    assert j["timeline"][0]["state"] == "FREE"
    assert j["reasons"] == []


def test_invalid_state_rejected() -> None:
    with pytest.raises(ValidationError):
        HostListItem(
            id=1,
            hostname="h",
            ssh_target="x",
            state="WAT",  # type: ignore[arg-type]
            current=HostCurrent(),
            heatmap=[],
        )


def test_settings_patch_allows_partial() -> None:
    p = SettingsPatchBody.model_validate({"load_busy_thr": 0.7})
    assert p.model_dump()["load_busy_thr"] == 0.7


def test_host_list_response_wraps_array() -> None:
    r = HostListResponse(hosts=[])
    assert r.model_dump() == {"hosts": [], "total": 0, "limit": 200, "offset": 0}


def test_host_info_serializes_category_and_group() -> None:
    """HostInfo 对外字段是 category/group,不再有 lab/team。"""
    h = HostInfo(
        id=1,
        hostname="h",
        ssh_target="root@x",
        category="GPU",
        group="ai",
        tags=["a"],
        state="FREE",
    )
    dumped = h.model_dump()
    assert dumped["category"] == "GPU"
    assert dumped["group"] == "ai"
    assert "group_name" not in dumped
    assert "lab" not in dumped and "team" not in dumped


def test_host_list_item_serializes_category_and_group() -> None:
    item = HostListItem(
        id=1,
        hostname="h",
        ssh_target="root@x",
        category="GPU",
        group="ai",
        state="FREE",
        current=HostCurrent(),
        heatmap=[],
    )
    dumped = item.model_dump()
    assert dumped["category"] == "GPU"
    assert dumped["group"] == "ai"
    assert "lab" not in dumped and "team" not in dumped
