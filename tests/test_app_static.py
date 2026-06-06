"""StaticFiles 挂载行为测试 —— 不依赖真实 frontend/dist。"""

from __future__ import annotations

import os
from pathlib import Path

import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from backend.app import create_app


@pytest_asyncio.fixture()
async def make_static_app(pg_dsn: str):  # type: ignore[no-untyped-def]
    """工厂 fixture:给定 static_dir 路径,返回一个 (client, app) 的 async ctx 管理器。"""
    os.environ["DUT_PULSE_SCHED"] = "0"

    async def _build(static_dir: Path):
        app = create_app(pg_dsn, static_dir=str(static_dir))
        transport = ASGITransport(app=app)
        client = AsyncClient(transport=transport, base_url="http://test")
        return app, client

    yield _build


async def test_no_dist_dir_root_404(tmp_path: Path, make_static_app) -> None:  # type: ignore[no-untyped-def]
    app, client = await make_static_app(tmp_path / "nope")
    async with client:
        async with app.router.lifespan_context(app):
            assert (await client.get("/health")).status_code == 200
            assert (await client.get("/")).status_code == 404


async def test_with_dist_serves_index_html(tmp_path: Path, make_static_app) -> None:  # type: ignore[no-untyped-def]
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text(
        "<!doctype html><html><body><div id='root'></div></body></html>",
        encoding="utf-8",
    )
    app, client = await make_static_app(dist)
    async with client:
        async with app.router.lifespan_context(app):
            r = await client.get("/")
            assert r.status_code == 200
            assert "id='root'" in r.text or 'id="root"' in r.text


async def test_api_routes_take_precedence_over_static(tmp_path: Path, make_static_app) -> None:  # type: ignore[no-untyped-def]
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<html>SPA</html>", encoding="utf-8")
    (dist / "health").write_text("STATIC_HEALTH", encoding="utf-8")
    app, client = await make_static_app(dist)
    async with client:
        async with app.router.lifespan_context(app):
            r = await client.get("/health")
            assert r.status_code == 200
            assert r.json()["ok"] is True
            assert "STATIC_HEALTH" not in r.text


async def test_static_assets_served(tmp_path: Path, make_static_app) -> None:  # type: ignore[no-untyped-def]
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html>x</html>", encoding="utf-8")
    (dist / "assets" / "app.js").write_text("console.log('hi')", encoding="utf-8")
    app, client = await make_static_app(dist)
    async with client:
        async with app.router.lifespan_context(app):
            r = await client.get("/assets/app.js")
            assert r.status_code == 200
            assert "console.log" in r.text
