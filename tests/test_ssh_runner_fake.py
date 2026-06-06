from __future__ import annotations

import asyncio

import pytest

from backend.ssh_runner import FakeSshExecutor, SshResult


@pytest.mark.asyncio
async def test_fake_returns_preset() -> None:
    fx = FakeSshExecutor({"root@h": ("hello", 0)})
    r = await fx.run("root@h", "echo hi", timeout=1)
    assert isinstance(r, SshResult)
    assert r.stdout == "hello" and r.exit_code == 0
    assert fx.calls == [("root@h", "echo hi", 1, None)]


@pytest.mark.asyncio
async def test_fake_tuple_key_hits() -> None:
    """When a (target, jump_target) tuple key is registered, it should match exactly."""
    fx = FakeSshExecutor({("root@h", "jump@j"): ("via-jump", 0), "root@h": ("direct", 0)})
    r = await fx.run("root@h", "echo hi", timeout=1, jump_target="jump@j")
    assert r.stdout == "via-jump"
    assert fx.calls == [("root@h", "echo hi", 1, "jump@j")]


@pytest.mark.asyncio
async def test_fake_falls_back_to_target_only_key() -> None:
    """No tuple key registered — fall back to bare target key."""
    fx = FakeSshExecutor({"root@h": ("direct", 0)})
    r = await fx.run("root@h", "echo hi", timeout=1, jump_target="jump@j")
    assert r.stdout == "direct"
    assert fx.calls == [("root@h", "echo hi", 1, "jump@j")]


@pytest.mark.asyncio
async def test_fake_jump_none_equivalent_to_omitting() -> None:
    """jump_target=None should behave identically to not passing the kwarg."""
    fx1 = FakeSshExecutor({"root@h": ("ok", 0)})
    fx2 = FakeSshExecutor({"root@h": ("ok", 0)})
    r1 = await fx1.run("root@h", "x", timeout=1)
    r2 = await fx2.run("root@h", "x", timeout=1, jump_target=None)
    assert r1 == r2
    assert fx1.calls == fx2.calls == [("root@h", "x", 1, None)]


@pytest.mark.asyncio
async def test_fake_raises_for_unknown_target() -> None:
    fx = FakeSshExecutor()
    with pytest.raises(ConnectionError):
        await fx.run("root@nope", "x", timeout=1)


@pytest.mark.asyncio
async def test_fake_propagates_exception() -> None:
    fx = FakeSshExecutor({"root@h": TimeoutError("boom")})
    with pytest.raises(TimeoutError):
        await fx.run("root@h", "x", timeout=1)


@pytest.mark.asyncio
async def test_fake_delay_supports_timeout() -> None:
    fx = FakeSshExecutor({"root@h": ("ok", 0)}, delay=0.5)
    with pytest.raises(asyncio.TimeoutError):
        await asyncio.wait_for(fx.run("root@h", "x", timeout=10), timeout=0.05)


@pytest.mark.asyncio
async def test_fake_with_stderr_form() -> None:
    fx = FakeSshExecutor({"root@h": ("", 1, "permission denied")})
    r = await fx.run("root@h", "x", timeout=1)
    assert r.exit_code == 1 and r.stderr == "permission denied"
