"""backend/main.py 工厂自检 —— 不真起 SSH。"""

from __future__ import annotations

from pathlib import Path


def test_main_module_importable(monkeypatch, tmp_path: Path) -> None:
    db = tmp_path / "db.sqlite"
    monkeypatch.setenv("DUT_PULSE_DB", str(db))

    # 重新 import:模块顶层 _build_app() 会跑一次
    import importlib
    import sys

    sys.modules.pop("backend.main", None)
    mod = importlib.import_module("backend.main")

    from fastapi import FastAPI

    assert isinstance(mod.app, FastAPI)
    assert mod.app.state.db_path == str(db)
    assert db.exists(), "init_db should have created the file"


def test_main_creates_parent_dir(monkeypatch, tmp_path: Path) -> None:
    nested = tmp_path / "deep" / "nested" / "db.sqlite"
    monkeypatch.setenv("DUT_PULSE_DB", str(nested))

    import importlib
    import sys

    sys.modules.pop("backend.main", None)
    importlib.import_module("backend.main")

    assert nested.parent.is_dir()
    assert nested.exists()


def test_main_passes_executor_to_lifespan(monkeypatch, tmp_path: Path) -> None:
    """启动后 app.state.scheduler 应在 lifespan 上下文里被注入。"""
    db = tmp_path / "db.sqlite"
    monkeypatch.setenv("DUT_PULSE_DB", str(db))

    import importlib
    import sys

    sys.modules.pop("backend.main", None)
    mod = importlib.import_module("backend.main")

    from fastapi.testclient import TestClient

    with TestClient(mod.app) as c:
        assert c.get("/health").status_code == 200
        # scheduler 在 lifespan 中起来
        assert mod.app.state.scheduler is not None
