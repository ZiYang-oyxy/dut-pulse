from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from httpx import ASGITransport, AsyncClient

from backend.app import create_app


def _host(host_id: int, hostname: str, category: str) -> dict[str, Any]:
    return {
        "id": host_id,
        "hostname": hostname,
        "ssh_target": f"root@{hostname}",
        "jump_target": None,
        "category": category,
        "group_name": None,
        "tags": [],
        "latest_ts": None,
        "latest_state": None,
        "latest_reachable": None,
        "latest_load_5m": None,
        "latest_nproc": None,
        "latest_load_ratio": None,
        "latest_cpu_idle_pct": None,
        "latest_disk_root_pct": None,
        "latest_mem_used_pct": None,
        "latest_active_users": None,
        "latest_min_idle_sec": None,
        "latest_top_user": None,
        "latest_top_user_from": None,
    }


class FakeConn:
    def __init__(self) -> None:
        self.hosts = [
            _host(1, "gpu-1", "gpu"),
            _host(2, "cpu-1", "cpu"),
            _host(3, "fpga-1", "fpga"),
        ]

    def _filtered_hosts(self, args: tuple[Any, ...]) -> list[dict[str, Any]]:
        if not args:
            return self.hosts
        category_arg = args[0]
        categories = category_arg if isinstance(category_arg, list) else [category_arg]
        return [h for h in self.hosts if h["category"] in categories]

    async def fetchval(self, sql: str, *args: Any) -> Any:
        if "COUNT(*)" in sql:
            return len(self._filtered_hosts(args))
        if "key='stale_days'" in sql:
            return None
        raise AssertionError(f"unexpected fetchval: {sql}")

    async def fetch(self, sql: str, *args: Any) -> list[dict[str, Any]]:
        if "SELECT h.*" in sql:
            return self._filtered_hosts(args)
        if "FROM samples" in sql or "FROM sessions" in sql or "FROM boots" in sql:
            return []
        raise AssertionError(f"unexpected fetch: {sql}")


class FakeAcquire:
    async def __aenter__(self) -> FakeConn:
        return FakeConn()

    async def __aexit__(self, *exc: object) -> None:
        return None


class FakePool:
    def acquire(self) -> FakeAcquire:
        return FakeAcquire()


async def test_hosts_repeated_category_filters_match_any_value() -> None:
    app = create_app("postgres://unused")
    app.state.repo = SimpleNamespace(pool=FakePool())
    transport = ASGITransport(app=app)

    async with AsyncClient(transport=transport, base_url="http://test") as client:
        r = await client.get("/api/hosts?category=gpu&category=cpu")

    assert r.status_code == 200
    assert {h["hostname"] for h in r.json()["hosts"]} == {"gpu-1", "cpu-1"}
    assert r.json()["total"] == 2
