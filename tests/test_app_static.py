"""StaticFiles 挂载行为测试 —— 不依赖真实 frontend/dist。"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from backend.app import create_app
from backend.db import init_db


def test_no_dist_dir_root_404(tmp_path: Path) -> None:
    db = tmp_path / "db.sqlite"
    init_db(db).close()
    # 指向不存在的 static_dir,挂载条件不满足
    app = create_app(db, static_dir=tmp_path / "nope")
    with TestClient(app) as c:
        assert c.get("/health").status_code == 200
        assert c.get("/").status_code == 404


def test_with_dist_serves_index_html(tmp_path: Path) -> None:
    db = tmp_path / "db.sqlite"
    init_db(db).close()
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text(
        "<!doctype html><html><body><div id='root'></div></body></html>",
        encoding="utf-8",
    )

    app = create_app(db, static_dir=dist)
    with TestClient(app) as c:
        r = c.get("/")
        assert r.status_code == 200
        assert "id='root'" in r.text or 'id="root"' in r.text


def test_api_routes_take_precedence_over_static(tmp_path: Path) -> None:
    """即使 static 挂在 /,/health 应仍然命中 API。"""
    db = tmp_path / "db.sqlite"
    init_db(db).close()
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<html>SPA</html>", encoding="utf-8")
    (dist / "health").write_text("STATIC_HEALTH", encoding="utf-8")  # 试图劫持

    app = create_app(db, static_dir=dist)
    with TestClient(app) as c:
        r = c.get("/health")
        assert r.status_code == 200
        assert r.json()["ok"] is True
        # 后端 API 仍然回 JSON,不会回到静态文件 STATIC_HEALTH
        assert "STATIC_HEALTH" not in r.text


def test_index_served_when_root_requested(tmp_path: Path) -> None:
    """`html=True` makes the directory request return index.html — the SPA entry."""
    db = tmp_path / "db.sqlite"
    init_db(db).close()
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<html>SPA-HTML</html>", encoding="utf-8")

    app = create_app(db, static_dir=dist)
    with TestClient(app) as c:
        # GET /  → directory hit → returns index.html
        r = c.get("/")
        assert r.status_code == 200
        assert "SPA-HTML" in r.text


def test_static_assets_served(tmp_path: Path) -> None:
    db = tmp_path / "db.sqlite"
    init_db(db).close()
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html>x</html>", encoding="utf-8")
    (dist / "assets" / "app.js").write_text("console.log('hi')", encoding="utf-8")

    app = create_app(db, static_dir=dist)
    with TestClient(app) as c:
        r = c.get("/assets/app.js")
        assert r.status_code == 200
        assert "console.log" in r.text
