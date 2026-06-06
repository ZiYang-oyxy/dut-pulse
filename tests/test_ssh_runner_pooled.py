from backend.ssh_runner import AsyncSshExecutor


class FakeConn:
    def __init__(self, counter):
        self.counter = counter

    async def run(self, command, check=False):
        class R:
            stdout, stderr, exit_status = "ok", "", 0

        return R()

    def close(self): ...
    async def wait_closed(self):
        return None


async def test_executor_pooled_reuses():
    counter: list[str] = []

    async def fake_connector(target, jump_target, timeout):
        counter.append(target)
        return FakeConn(counter)

    ex = AsyncSshExecutor(pooled=True, connector=fake_connector)
    await ex.run("root@h1", "echo", timeout=5)
    await ex.run("root@h1", "echo", timeout=5)
    assert counter.count("root@h1") == 1
    await ex.close()
