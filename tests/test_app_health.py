"""/health endpoint tests."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from backend.app import create_app
from backend.db import init_db
from backend.version import __version__


def test_health_ok(tmp_path: Path) -> None:
    db = tmp_path / "db.sqlite"
    init_db(db).close()
    with TestClient(create_app(db)) as client:
        r = client.get("/health")
        assert r.status_code == 200
        assert r.json() == {"ok": True, "version": __version__}


def test_root_404(tmp_path: Path) -> None:
    db = tmp_path / "db.sqlite"
    init_db(db).close()
    # 用 tmp_path 下不存在的 static_dir 强制不挂载,保证 / 真的 404
    with TestClient(create_app(db, static_dir=tmp_path / "no-static")) as client:
        r = client.get("/")
        assert r.status_code == 404
