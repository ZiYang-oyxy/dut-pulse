"""持久化后端抽象。

`Repo` 协议覆盖 collector / scheduler / api 真正会调用的数据访问操作。
当前唯一实现是 `PgRepo` (asyncpg + TimescaleDB);DSN 形如:

    postgres://user:pass@host:port/db   (postgresql:// 同义)
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from backend.models import HostCredential, HostIn, HostOut, HostPatch, SampleIn, SampleRow


class Repo(Protocol):
    """后端无关的数据访问协议(全 async)。"""

    # ---------- lifecycle ----------
    async def init(self) -> None: ...
    async def close(self) -> None: ...

    # ---------- hosts ----------
    async def add_host(self, host: HostIn, *, now: int | None = None) -> HostOut: ...
    async def get_host(self, host_id: int) -> HostOut | None: ...
    async def get_host_by_target(self, ssh_target: str) -> HostOut | None: ...
    async def list_hosts(self, *, enabled_only: bool = False) -> list[HostOut]: ...
    async def update_host(
        self, host_id: int, patch: HostPatch, *, now: int | None = None
    ) -> HostOut | None: ...
    async def delete_host(self, host_id: int) -> bool: ...

    # ---------- credentials ----------
    async def upsert_host_credential(
        self,
        host_id: int,
        *,
        auth_type: str,
        username: str,
        secret_enc: str,
        now: int | None = None,
    ) -> HostCredential: ...
    async def get_host_credential(self, host_id: int) -> HostCredential | None: ...
    async def delete_host_credential(self, host_id: int) -> bool: ...
    async def mark_credential_used(self, host_id: int, *, now: int | None = None) -> None: ...
    async def mark_credential_error(
        self, host_id: int, error: str, *, now: int | None = None
    ) -> None: ...

    # ---------- samples (write path) ----------
    async def insert_sample(self, host_id: int, s: SampleIn) -> int: ...
    async def latest_sample(self, host_id: int) -> SampleRow | None: ...

    # ---------- host_latest projection ----------
    async def upsert_host_latest(self, host_id: int, **fields: Any) -> None: ...
    async def get_host_latest_map(self, host_ids: list[int]) -> dict[int, dict[str, Any]]: ...

    # ---------- state changes ----------
    async def record_state_change(
        self,
        host_id: int,
        ts: int,
        from_state: str | None,
        to_state: str,
        who: str | None = None,
    ) -> int: ...

    # ---------- sessions ----------
    async def upsert_session(
        self,
        host_id: int,
        user: str,
        from_ip: str | None,
        tty: str | None,
        login_ts: int,
        logout_ts: int | None,
    ) -> None: ...
    async def latest_login_ts(self, host_id: int) -> int | None: ...
    async def mark_open_sessions_closed(self, host_id: int, ts: int) -> int: ...

    # ---------- boots ----------
    async def upsert_boot(self, host_id: int, boot_ts: int) -> None: ...

    # ---------- settings ----------
    async def get_all_settings(self) -> dict[str, Any]: ...
    async def update_settings(self, patch: dict[str, Any]) -> dict[str, Any]: ...

    # ---------- prune ----------
    async def prune_old_data(self, **kw: Any) -> Any: ...


def make_repo(dsn: str) -> Repo:
    """按 DSN 构造 Repo 后端。当前仅支持 postgres://。"""
    if dsn.startswith(("postgres://", "postgresql://")):
        from backend.repo.repo import PgRepo

        return PgRepo(dsn)
    raise ValueError(
        f"unsupported DSN scheme: {dsn!r} (only postgres:// / postgresql:// supported)"
    )


__all__ = ["Repo", "make_repo"]
