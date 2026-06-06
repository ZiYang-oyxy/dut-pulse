"""API 响应/请求 Pydantic v2 模型。

与 `backend/models.py`(storage 层)解耦:storage 模型跟 SQLite 表行走,
API 模型跟前端契约走。中间映射在每个 endpoint 里显式写,避免 leaky abstraction。
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

State = Literal["BUSY", "OCCUPIED", "IDLE_R", "FREE", "UNREACH"]
Window = Literal["24h", "7d", "30d"]


class SummaryCounts(BaseModel):
    model_config = ConfigDict(extra="forbid")
    BUSY: int = 0
    OCCUPIED: int = 0
    IDLE_R: int = 0
    FREE: int = 0
    UNREACH: int = 0
    STALE: int = 0


class SummaryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    last_sample_ts: int | None
    counts: SummaryCounts
    total: int


class FacetsResponse(BaseModel):
    """筛选选项的全集来源。基于全部 enabled hosts 去重排序,与列表过滤解耦。"""

    model_config = ConfigDict(extra="forbid")
    categories: list[str] = Field(default_factory=list)
    groups: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)


class HostCurrent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    load_ratio: float | None = None
    load_5m: float | None = None
    nproc: int | None = None
    active_users: int | None = None
    min_idle_sec: int | None = None
    top_user: str | None = None
    top_user_from: str | None = None
    disk_root_pct: int | None = None
    cpu_busy_pct: float | None = None
    mem_used_pct: float | None = None
    last_login_ts: int | None = None


class HostListItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: int
    hostname: str
    ssh_target: str
    jump_target: str | None = None
    category: str | None = None
    group: str | None = None
    tags: list[str] = Field(default_factory=list)
    state: State | Literal["UNREACH"]
    stale: bool = False
    current: HostCurrent
    heatmap: list[str]
    vacancy_rate: float | None = None
    login_heatmap: list[int] = Field(default_factory=list)
    reboot_heatmap: list[int] = Field(default_factory=list)


class HostListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    hosts: list[HostListItem]
    total: int = 0
    limit: int = 200
    offset: int = 0


class HostKpi(BaseModel):
    model_config = ConfigDict(extra="forbid")
    load_ratio: float | None = None
    load_5m: float | None = None
    nproc: int | None = None
    active_users: int | None = None
    min_idle_sec: int | None = None
    disk_root_pct: int | None = None
    disk_root_free_gb: float | None = None
    cpu_busy_pct: float | None = None
    mem_used_pct: float | None = None
    users_7d: int = 0
    logins_7d: int = 0


class TimelineSegment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ts: int
    state: State
    duration_sec: int


class SessionItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    user: str
    from_ip: str | None = None
    login_ts: int
    logout_ts: int | None = None
    duration_sec: int
    alive: bool


class HostInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: int
    hostname: str
    ssh_target: str
    jump_target: str | None = None
    category: str | None = None
    group: str | None = None
    tags: list[str] = Field(default_factory=list)
    enabled: bool = True
    notes: str | None = None
    state: State
    stale: bool = False


class HostDetail(BaseModel):
    model_config = ConfigDict(extra="forbid")
    host: HostInfo
    kpi: HostKpi
    reasons: list[str] = Field(default_factory=list)
    timeline: list[TimelineSegment]
    sessions: list[SessionItem]


class SettingsResponse(BaseModel):
    model_config = ConfigDict(extra="allow")


class SettingsPatchBody(BaseModel):
    model_config = ConfigDict(extra="allow")


class SampleNowResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ok: bool
    state: State
    ts: int
    error: str | None = None


class ErrorResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    error: str
    trace_id: str
