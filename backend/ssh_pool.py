"""按 (target, jump_target) 复用 asyncssh 连接的连接池。

每个 key 一把锁,首次并发只建一条连接;run() 失败即丢弃缓存连接,下次重建。
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from backend.ssh_runner import SshResult, parse_target

log = logging.getLogger("dut_pulse.ssh_pool")

Connector = Callable[[str, str | None, float], Awaitable[Any]]


async def _default_connector(target: str, jump_target: str | None, timeout: float) -> Any:
    import asyncssh

    user, host, port = parse_target(target)
    kwargs: dict[str, Any] = dict(
        host=host,
        port=port,
        username=user,
        known_hosts=None,
        connect_timeout=timeout,
        login_timeout=timeout,
    )
    if jump_target is not None:
        ju, jh, jp = parse_target(jump_target)
        jump = await asyncssh.connect(
            host=jh,
            port=jp,
            username=ju,
            known_hosts=None,
            connect_timeout=timeout,
            login_timeout=timeout,
        )
        kwargs["tunnel"] = jump
    else:
        jump = None
    try:
        return await asyncssh.connect(**kwargs)
    except BaseException:
        # 第二段连接失败时,关掉已建立的 jump,避免 socket 悬挂(fd 泄漏)
        if jump is not None:
            try:
                jump.close()
                await jump.wait_closed()
            except Exception:  # noqa: BLE001
                pass
        raise


class SshConnectionPool:
    def __init__(self, *, connector: Connector | None = None) -> None:
        self._connector: Connector = connector or _default_connector
        self._conns: dict[tuple[str, str | None], Any] = {}
        self._locks: dict[tuple[str, str | None], asyncio.Lock] = {}

    def _lock(self, key: tuple[str, str | None]) -> asyncio.Lock:
        if key not in self._locks:
            self._locks[key] = asyncio.Lock()
        return self._locks[key]

    async def _get(self, key: tuple[str, str | None], timeout: float) -> Any:
        async with self._lock(key):
            conn = self._conns.get(key)
            if conn is None:
                conn = await self._connector(key[0], key[1], timeout)
                self._conns[key] = conn
            return conn

    async def _drop(self, key: tuple[str, str | None]) -> None:
        conn = self._conns.pop(key, None)
        if conn is not None:
            try:
                conn.close()
                await conn.wait_closed()
            except Exception:  # noqa: BLE001
                pass

    async def run(
        self, target: str, command: str, *, timeout: float, jump_target: str | None = None
    ) -> SshResult:
        key = (target, jump_target)
        conn = await self._get(key, timeout)
        try:
            res = await asyncio.wait_for(conn.run(command, check=False), timeout=timeout)
        except Exception:
            await self._drop(key)
            raise
        return SshResult(
            stdout=res.stdout or "",
            stderr=res.stderr or "",
            exit_code=int(res.exit_status if res.exit_status is not None else -1),
        )

    async def close_all(self) -> None:
        for key in list(self._conns):
            await self._drop(key)
        self._locks.clear()
