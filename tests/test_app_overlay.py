import asyncio
import os
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient

from backend.app import create_app
from backend.overlay import HostOverlay, OverlayEntry


class _FakeConn:
    """最小 fake:list/detail 路由跑通所需的 fetch/fetchval/fetchrow。

    该 fake 用 SQL 文本前缀路由;修改 app.py 里 list/detail 的 SELECT 语句时,
    需同步更新此处的前缀匹配。
    """

    async def fetch(self, sql, *a):
        s = sql.strip()
        # heatmap / sessions / boots / changes 等子查询 — 返回空列表即可
        if s.startswith("SELECT h.*, hl.ts"):  # list_hosts 主查询
            return [
                {
                    "id": 1,
                    "hostname": "R0A",
                    "ssh_target": "root@ip",
                    "jump_target": None,
                    "category": "emu",
                    "group_name": "Z3",
                    "tags": [],
                    "enabled": True,
                    "notes": None,
                    "latest_ts": None,
                    "latest_state": "FREE",
                    "latest_reachable": True,
                    "latest_load_5m": 0,
                    "latest_nproc": 8,
                    "latest_load_ratio": 0,
                    "latest_cpu_idle_pct": 100,
                    "latest_disk_root_pct": 10,
                    "latest_mem_used_pct": 20,
                    "latest_active_users": 0,
                    "latest_min_idle_sec": None,
                    "latest_top_user": None,
                    "latest_top_user_from": None,
                }
            ]
        return []

    async def fetchval(self, sql, *a):
        if "count(" in sql.lower():
            return 1
        return None

    async def fetchrow(self, sql, *a):
        s = sql.strip()
        if s.startswith("SELECT * FROM hosts WHERE id="):
            return {
                "id": 1,
                "hostname": "R0A",
                "ssh_target": "root@ip",
                "jump_target": None,
                "category": "emu",
                "group_name": "Z3",
                "tags": [],
                "enabled": True,
                "notes": None,
            }
        # win_row: COUNT(*) AS logins / users — 不能是 None
        if "logins" in s or (s.startswith("select count(*)") and "sessions" in s.lower()):
            return {"logins": 0, "users": 0}
        if s.startswith("select count(*) as logins"):
            return {"logins": 0, "users": 0}
        # latest sample / last_login / last_reboot — None 可以
        return None


class _Acquire:
    async def __aenter__(self):
        return _FakeConn()

    async def __aexit__(self, *a):
        return False


class FakePool:
    def acquire(self):
        return _Acquire()


class _GoodProvider:
    async def fetch_markers(self, hosts, now_ts):
        return {
            h.id: HostOverlay(
                marker=True,
                marker_label="alice",
                marker_tooltip="proj",
                entries=[],
            )
            for h in hosts
        }

    async def fetch_host(self, host, now_ts):
        return HostOverlay(
            marker=True,
            marker_label="alice",
            marker_tooltip="proj",
            entries=[OverlayEntry(100, 200, "alice", "proj · x")],
        )


class _BoomProvider:
    async def fetch_markers(self, hosts, now_ts):
        raise RuntimeError("boom")

    async def fetch_host(self, host, now_ts):
        raise RuntimeError("boom")


class _SlowProvider:
    async def fetch_markers(self, hosts, now_ts):
        await asyncio.sleep(10)

    async def fetch_host(self, host, now_ts):
        await asyncio.sleep(10)


def _make(provider):
    app = create_app("postgres://unused")
    app.state.repo = SimpleNamespace(pool=FakePool())
    app.state.overlay = provider
    return app


@pytest.fixture
def anyio_backend():
    return "asyncio"


async def _get(app, url):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        return await c.get(url)


@pytest.mark.anyio
async def test_list_with_overlay():
    app = _make(_GoodProvider())
    r = await _get(app, "/api/hosts?limit=10")
    assert r.status_code == 200
    h = r.json()["hosts"][0]
    assert h["overlay"]["marker"] is True and h["overlay"]["marker_label"] == "alice"
    health = (await _get(app, "/health")).json()["overlay"]
    assert health["scope"] == "process"
    assert health["process_id"] == os.getpid()
    assert health["enabled"] is True
    assert health["last_operation"] == "markers"
    assert health["last_success_ts"] is not None
    assert health["consecutive_failures"] == 0
    assert health["last_result_count"] == 1
    assert health["last_latency_ms"] >= 0


@pytest.mark.anyio
async def test_list_no_provider_no_field():
    r = await _get(_make(None), "/api/hosts?limit=10")
    assert r.status_code == 200
    assert "overlay" not in r.json()["hosts"][0]


@pytest.mark.anyio
async def test_list_provider_boom_still_200():
    app = _make(_BoomProvider())
    r = await _get(app, "/api/hosts?limit=10")
    assert r.status_code == 200
    assert "overlay" not in r.json()["hosts"][0]
    health = (await _get(app, "/health")).json()["overlay"]
    assert health["last_error_ts"] is not None
    assert health["last_error_type"] == "RuntimeError"
    assert health["consecutive_failures"] == 1


@pytest.mark.anyio
async def test_detail_with_overlay_toplevel():
    app = _make(_GoodProvider())
    r = await _get(app, "/api/hosts/1")
    assert r.status_code == 200
    body = r.json()
    assert body["overlay"]["entries"][0]["label"] == "alice"  # 顶层,非 body["host"]
    health = (await _get(app, "/health")).json()["overlay"]
    assert health["last_operation"] == "host"
    assert health["last_result_count"] == 1


@pytest.mark.anyio
async def test_list_provider_timeout_still_200():
    app = _make(_SlowProvider())
    app.state.overlay_timeout = 0.01
    r = await _get(app, "/api/hosts?limit=10")
    assert r.status_code == 200
    assert "overlay" not in r.json()["hosts"][0]


@pytest.mark.anyio
async def test_detail_no_provider_no_field():
    r = await _get(_make(None), "/api/hosts/1")
    assert r.status_code == 200
    assert "overlay" not in r.json()
