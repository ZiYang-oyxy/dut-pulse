from __future__ import annotations

from unittest.mock import ANY

import pytest

from backend.ssh_runner import AsyncSshExecutor, FakeSshExecutor, SshResult


@pytest.mark.asyncio
async def test_fake_run_with_password_returns_matching_response() -> None:
    fx = FakeSshExecutor(
        password_responses={
            ("root@h", None, "secret"): ("ok", 0),
        }
    )

    r = await fx.run_with_password("root@h", "uptime", password="secret", timeout=3)

    assert isinstance(r, SshResult)
    assert r.stdout == "ok"
    assert r.exit_code == 0
    assert fx.password_calls == [("root@h", "uptime", "***", 3, None)]


@pytest.mark.asyncio
async def test_fake_run_with_password_raises_for_wrong_password() -> None:
    fx = FakeSshExecutor(
        password_responses={
            ("root@h", None, "secret"): ("ok", 0),
        }
    )

    with pytest.raises(PermissionError, match="password auth failed"):
        await fx.run_with_password("root@h", "uptime", password="wrong", timeout=3)

    assert fx.password_calls == [("root@h", "uptime", "***", 3, None)]


@pytest.mark.asyncio
async def test_async_run_with_password_uses_password_auth_without_keys(monkeypatch) -> None:
    import asyncssh

    connect_calls: list[dict[str, object]] = []

    class FakeConn:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args: object) -> None:
            return None

        async def run(self, command: str, check: bool = False):
            assert command == "uptime"
            assert check is False

            class R:
                stdout = "ok"
                stderr = ""
                exit_status = 0

            return R()

    def fake_connect(**kwargs: object) -> FakeConn:
        connect_calls.append(kwargs)
        return FakeConn()

    monkeypatch.setattr(asyncssh, "connect", fake_connect)
    ex = AsyncSshExecutor(pooled=False, client_keys=["/tmp/id_rsa"])

    r = await ex.run_with_password("root@h:2222", "uptime", password="secret", timeout=5)

    assert r == SshResult(stdout="ok", stderr="", exit_code=0)
    assert connect_calls == [
        {
            "host": "h",
            "port": 2222,
            "username": "root",
            "known_hosts": None,
            "connect_timeout": 5,
            "login_timeout": 5,
            "password": "secret",
            "client_keys": [],
        }
    ]


@pytest.mark.asyncio
async def test_async_run_with_password_supports_jump_target(monkeypatch) -> None:
    import asyncssh

    connect_calls: list[dict[str, object]] = []

    class FakeConn:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args: object) -> None:
            return None

        async def run(self, command: str, check: bool = False):
            class R:
                stdout = "via-jump"
                stderr = ""
                exit_status = 0

            return R()

    def fake_connect(**kwargs: object) -> FakeConn:
        connect_calls.append(kwargs)
        return FakeConn()

    monkeypatch.setattr(asyncssh, "connect", fake_connect)
    ex = AsyncSshExecutor(pooled=False)

    r = await ex.run_with_password(
        "root@h", "uptime", password="secret", timeout=5, jump_target="jump@j"
    )

    assert r.stdout == "via-jump"
    assert len(connect_calls) == 2
    assert connect_calls[0] == {
        "host": "j",
        "port": 22,
        "username": "jump",
        "known_hosts": None,
        "connect_timeout": 5,
        "login_timeout": 5,
    }
    assert connect_calls[1] == {
        "host": "h",
        "port": 22,
        "username": "root",
        "known_hosts": None,
        "connect_timeout": 5,
        "login_timeout": 5,
        "password": "secret",
        "client_keys": [],
        "tunnel": ANY,
    }
