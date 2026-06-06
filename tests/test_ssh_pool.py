import asyncio

import pytest

from backend.ssh_pool import SshConnectionPool


class FakeConn:
    def __init__(self, counter, *, broken_on_run=False):
        self.counter = counter
        self.broken_on_run = broken_on_run
        self.closed = False

    async def run(self, command, check=False):
        if self.broken_on_run:
            raise ConnectionError("conn dead")

        class R:
            stdout, stderr, exit_status = "ok", "", 0

        return R()

    def close(self):
        self.closed = True

    async def wait_closed(self):
        return None


def make_connector(counter, *, sequence=None):
    seq = list(sequence or [])

    async def connector(target, jump_target, timeout):
        counter.append(target)
        if seq:
            return seq.pop(0)
        return FakeConn(counter)

    return connector


async def test_reuses_connection_for_same_target():
    counter: list[str] = []
    pool = SshConnectionPool(connector=make_connector(counter))
    await pool.run("root@h1", "echo", timeout=5)
    await pool.run("root@h1", "echo", timeout=5)
    assert counter.count("root@h1") == 1


async def test_rebuilds_after_connection_error():
    counter: list[str] = []
    bad, good = FakeConn(counter, broken_on_run=True), FakeConn(counter)
    pool = SshConnectionPool(connector=make_connector(counter, sequence=[bad, good]))
    with pytest.raises(ConnectionError):
        await pool.run("root@h1", "echo", timeout=5)
    res = await pool.run("root@h1", "echo", timeout=5)
    assert res.exit_code == 0
    assert counter.count("root@h1") == 2


async def test_concurrent_first_run_builds_once():
    counter: list[str] = []
    pool = SshConnectionPool(connector=make_connector(counter))
    await asyncio.gather(*[pool.run("root@h1", "echo", timeout=5) for _ in range(8)])
    assert counter.count("root@h1") == 1


async def test_close_all_clears_cache():
    counter: list[str] = []
    pool = SshConnectionPool(connector=make_connector(counter))
    await pool.run("root@h1", "echo", timeout=5)
    await pool.close_all()
    await pool.run("root@h1", "echo", timeout=5)
    assert counter.count("root@h1") == 2
