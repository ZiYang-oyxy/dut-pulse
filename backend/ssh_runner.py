"""SSH execution abstraction.

Production: `AsyncSshExecutor` uses asyncssh.
Tests: `FakeSshExecutor` returns canned responses by target.

We intentionally keep the interface tiny — the collector only ever runs ONE
aggregated command per host (see spec §4.3). No streaming, no SFTP.
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from typing import Any, Final, Protocol


@dataclass(frozen=True, slots=True)
class SshResult:
    stdout: str
    stderr: str
    exit_code: int


class SshExecutor(Protocol):
    async def run(
        self,
        target: str,
        command: str,
        *,
        timeout: float,
        jump_target: str | None = None,
    ) -> SshResult: ...

    async def run_with_password(
        self,
        target: str,
        command: str,
        *,
        password: str,
        timeout: float,
        jump_target: str | None = None,
    ) -> SshResult: ...


class FakeSshExecutor:
    """Test double — return preset responses keyed by target.

    `responses` keys may be:
      - bare target string `"root@h"`, or
      - `(target, jump_target)` tuple for jump-host-aware fixtures.

    Lookup order: tuple `(target, jump_target)` first; on miss, fall back to
    bare `target`. If neither exists, raise ConnectionError.

    Values may be `(stdout, exit_code)`, `(stdout, exit_code, stderr)`, or an
    Exception instance to be raised.

    Optional `delay` simulates network latency for timeout tests.
    Optional `concurrency_observer` is appended-to while a call is in flight,
    used to assert semaphore capping.
    """

    def __init__(
        self,
        responses: dict[object, object] | None = None,
        *,
        password_responses: dict[object, object] | None = None,
        delay: float = 0.0,
        concurrency_observer: list[int] | None = None,
    ) -> None:
        self.responses = responses or {}
        self.password_responses = password_responses or {}
        self.delay = delay
        self.concurrency_observer = concurrency_observer
        self.calls: list[tuple[str, str, float, str | None]] = []
        self.password_calls: list[tuple[str, str, str, float, str | None]] = []

    async def run(
        self,
        target: str,
        command: str,
        *,
        timeout: float,
        jump_target: str | None = None,
    ) -> SshResult:
        self.calls.append((target, command, timeout, jump_target))
        if self.concurrency_observer is not None:
            self.concurrency_observer.append(1)
        try:
            if self.delay:
                await asyncio.sleep(self.delay)
            tuple_key = (target, jump_target)
            if tuple_key in self.responses:
                preset = self.responses[tuple_key]
            elif target in self.responses:
                preset = self.responses[target]
            else:
                raise ConnectionError("no fake response")
            if isinstance(preset, BaseException):
                raise preset
            if len(preset) == 2:  # type: ignore[arg-type]
                stdout, code = preset  # type: ignore[misc]
                stderr = ""
            else:
                stdout, code, stderr = preset  # type: ignore[misc]
            return SshResult(stdout=stdout, stderr=stderr, exit_code=int(code))
        finally:
            if self.concurrency_observer is not None:
                self.concurrency_observer.pop()

    async def run_with_password(
        self,
        target: str,
        command: str,
        *,
        password: str,
        timeout: float,
        jump_target: str | None = None,
    ) -> SshResult:
        self.password_calls.append((target, command, "***", timeout, jump_target))
        if self.delay:
            await asyncio.sleep(self.delay)
        key = (target, jump_target, password)
        if key not in self.password_responses:
            raise PermissionError("password auth failed")
        preset = self.password_responses[key]
        if isinstance(preset, BaseException):
            raise preset
        if len(preset) == 2:  # type: ignore[arg-type]
            stdout, code = preset  # type: ignore[misc]
            stderr = ""
        else:
            stdout, code, stderr = preset  # type: ignore[misc]
        return SshResult(stdout=stdout, stderr=stderr, exit_code=int(code))


_TARGET_RE: Final[re.Pattern[str]] = re.compile(
    r"^(?P<user>[^@]+)@(?P<host>[^:]+)(?::(?P<port>\d+))?$"
)


def parse_target(target: str) -> tuple[str, str, int]:
    """`user@host[:port]` -> (user, host, port). Default port 22."""
    m = _TARGET_RE.match(target.strip())
    if not m:
        raise ValueError(f"bad ssh target: {target!r}")
    return m.group("user"), m.group("host"), int(m.group("port") or 22)


class AsyncSshExecutor:
    """asyncssh-based executor — production default.

    With pooled=True (default) reuses one asyncssh connection per (target, jump_target);
    pooled=False keeps the legacy fresh-connection-per-call path for fallback.
    """

    def __init__(
        self,
        *,
        known_hosts: str | None = None,
        client_keys: list[str] | None = None,
        pooled: bool = True,
        connector: Any = None,
    ) -> None:
        self.known_hosts = known_hosts
        self.client_keys = client_keys
        self._pool = None
        if pooled:
            from backend.ssh_pool import SshConnectionPool
            self._pool = SshConnectionPool(connector=connector)

    async def close(self) -> None:
        if self._pool is not None:
            await self._pool.close_all()

    def _connect_kwargs(self, target: str, timeout: float) -> dict[str, Any]:
        user, host, port = parse_target(target)
        # asyncssh quirk: client_keys=None 表示"禁用公钥认证",而不是"使用默认 key"。
        # 想走 ~/.ssh/id_* 自动发现要省略 client_keys。
        kwargs: dict[str, Any] = dict(
            host=host,
            port=port,
            username=user,
            known_hosts=self.known_hosts,
            connect_timeout=timeout,
            login_timeout=timeout,
        )
        if self.client_keys is not None:
            kwargs["client_keys"] = self.client_keys
        return kwargs

    async def run(
        self,
        target: str,
        command: str,
        *,
        timeout: float,
        jump_target: str | None = None,
    ) -> SshResult:
        if self._pool is not None:
            return await self._pool.run(
                target, command, timeout=timeout, jump_target=jump_target
            )
        return await self._run_fresh(target, command, timeout=timeout, jump_target=jump_target)

    async def _run_fresh(
        self,
        target: str,
        command: str,
        *,
        timeout: float,
        jump_target: str | None = None,
    ) -> SshResult:
        import asyncssh

        dut_kwargs = self._connect_kwargs(target, timeout)
        if jump_target is None:
            async with asyncssh.connect(**dut_kwargs) as conn:
                res = await asyncio.wait_for(conn.run(command, check=False), timeout=timeout)
                return SshResult(
                    stdout=res.stdout or "",
                    stderr=res.stderr or "",
                    exit_code=int(res.exit_status if res.exit_status is not None else -1),
                )
        jump_kwargs = self._connect_kwargs(jump_target, timeout)
        async with asyncssh.connect(**jump_kwargs) as jump_conn:
            dut_kwargs["tunnel"] = jump_conn
            async with asyncssh.connect(**dut_kwargs) as conn:
                res = await asyncio.wait_for(conn.run(command, check=False), timeout=timeout)
                return SshResult(
                    stdout=res.stdout or "",
                    stderr=res.stderr or "",
                    exit_code=int(res.exit_status if res.exit_status is not None else -1),
                )

    async def run_with_password(
        self,
        target: str,
        command: str,
        *,
        password: str,
        timeout: float,
        jump_target: str | None = None,
    ) -> SshResult:
        import asyncssh

        dut_kwargs = self._connect_kwargs(target, timeout)
        dut_kwargs["password"] = password
        dut_kwargs["client_keys"] = []
        if jump_target is None:
            async with asyncssh.connect(**dut_kwargs) as conn:
                res = await asyncio.wait_for(conn.run(command, check=False), timeout=timeout)
                return SshResult(
                    stdout=res.stdout or "",
                    stderr=res.stderr or "",
                    exit_code=int(res.exit_status if res.exit_status is not None else -1),
                )
        jump_kwargs = self._connect_kwargs(jump_target, timeout)
        async with asyncssh.connect(**jump_kwargs) as jump_conn:
            dut_kwargs["tunnel"] = jump_conn
            async with asyncssh.connect(**dut_kwargs) as conn:
                res = await asyncio.wait_for(conn.run(command, check=False), timeout=timeout)
                return SshResult(
                    stdout=res.stdout or "",
                    stderr=res.stderr or "",
                    exit_code=int(res.exit_status if res.exit_status is not None else -1),
                )
