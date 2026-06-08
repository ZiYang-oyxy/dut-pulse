"""Domain models — Pydantic v2.

These are storage-layer shapes; API responses (plan-04) live in `backend/api/schemas.py`.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

State = Literal["BUSY", "OCCUPIED", "IDLE_R", "FREE", "UNREACH", "AUTHFAIL"]


class HostIn(BaseModel):
    """Input shape for adding/updating a host. All optional fields default to None."""

    model_config = ConfigDict(extra="forbid")

    hostname: str = Field(min_length=1, max_length=128)
    ssh_target: str = Field(min_length=3, max_length=256)  # e.g. root@1.2.3.4
    jump_target: str | None = Field(default=None, max_length=256)
    category: str | None = None
    group_name: str | None = None
    tags: list[str] = Field(default_factory=list)
    enabled: bool = True
    notes: str | None = None


class HostPatch(BaseModel):
    """Partial update; any field may be omitted."""

    model_config = ConfigDict(extra="forbid")

    hostname: str | None = None
    ssh_target: str | None = None
    jump_target: str | None = None
    category: str | None = None
    group_name: str | None = None
    tags: list[str] | None = None
    enabled: bool | None = None
    notes: str | None = None


class HostOut(HostIn):
    id: int
    created_at: int
    updated_at: int


class HostCredential(BaseModel):
    """Encrypted per-host SSH fallback credential."""

    model_config = ConfigDict(extra="ignore")

    host_id: int
    auth_type: Literal["password"]
    username: str
    secret_enc: str
    created_at: int
    updated_at: int
    last_used_at: int | None = None
    last_error: str | None = None


class HostCredentialPublic(BaseModel):
    """Safe credential metadata for CLI/API output."""

    host_id: int
    auth_type: Literal["password"]
    username: str
    created_at: int
    updated_at: int
    last_used_at: int | None = None
    last_error: str | None = None


class SampleRow(BaseModel):
    """A row from the `samples` table."""

    model_config = ConfigDict(extra="ignore")

    id: int
    host_id: int
    ts: int
    reachable: bool
    load_5m: float | None = None
    nproc: int | None = None
    load_ratio: float | None = None
    cpu_idle_pct: float | None = None
    mem_used_pct: float | None = None
    disk_root_pct: int | None = None
    active_users: int | None = None
    min_idle_sec: int | None = None
    top_user: str | None = None
    top_user_from: str | None = None
    raw_excerpt: str | None = None
    state: State
    error: str | None = None
    reasons: list[str] = Field(default_factory=list)


class SampleIn(BaseModel):
    """What collector hands to the DB layer for one sample."""

    model_config = ConfigDict(extra="forbid")

    ts: int
    reachable: bool
    state: State
    load_5m: float | None = None
    nproc: int | None = None
    load_ratio: float | None = None
    cpu_idle_pct: float | None = None
    mem_used_pct: float | None = None
    disk_root_pct: int | None = None
    active_users: int | None = None
    min_idle_sec: int | None = None
    top_user: str | None = None
    top_user_from: str | None = None
    raw_excerpt: str | None = None
    error: str | None = None
    reasons: list[str] = Field(default_factory=list)


class SessionRow(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: int
    host_id: int
    user: str
    from_ip: str | None = None
    tty: str | None = None
    login_ts: int
    logout_ts: int | None = None
