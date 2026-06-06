"""deps.py — 单元测试。"""

from __future__ import annotations

from pathlib import Path

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from backend.db import init_db
from backend.deps import get_conn, get_db_settings, get_scheduler


def _make_app(db_path: Path | None = None, scheduler: object | None = None) -> FastAPI:
    app = FastAPI()
    if db_path is not None:
        app.state.db_path = str(db_path)
    if scheduler is not None:
        app.state.scheduler = scheduler

    @app.get("/probe-conn")
    def probe_conn(conn=Depends(get_conn)):  # type: ignore[no-untyped-def]  # noqa: B008
        row = conn.execute("SELECT 1 AS x").fetchone()
        return {"x": row["x"]}

    @app.get("/probe-cfg")
    def probe_cfg(cfg=Depends(get_db_settings)):  # type: ignore[no-untyped-def]  # noqa: B008
        return {"keys": sorted(cfg.keys())}

    @app.get("/probe-sched")
    def probe_sched(sched=Depends(get_scheduler)):  # type: ignore[no-untyped-def]  # noqa: B008
        return {"name": type(sched).__name__}

    return app


def test_get_conn_yields_working_connection(tmp_path: Path) -> None:
    db = tmp_path / "db.sqlite"
    init_db(db).close()
    client = TestClient(_make_app(db_path=db))
    r = client.get("/probe-conn")
    assert r.status_code == 200
    assert r.json() == {"x": 1}


def test_get_conn_503_when_no_db_path() -> None:
    client = TestClient(_make_app())
    r = client.get("/probe-conn")
    assert r.status_code == 503


def test_get_db_settings_returns_defaults(tmp_path: Path) -> None:
    db = tmp_path / "db.sqlite"
    init_db(db).close()
    client = TestClient(_make_app(db_path=db))
    r = client.get("/probe-cfg")
    assert r.status_code == 200
    keys = r.json()["keys"]
    assert "load_busy_thr" in keys and "stale_days" in keys


def test_get_scheduler_503_when_unset(tmp_path: Path) -> None:
    db = tmp_path / "db.sqlite"
    init_db(db).close()
    client = TestClient(_make_app(db_path=db))
    r = client.get("/probe-sched")
    assert r.status_code == 503


def test_get_scheduler_returns_app_state(tmp_path: Path) -> None:
    class FakeSched:
        pass

    db = tmp_path / "db.sqlite"
    init_db(db).close()
    sched = FakeSched()
    client = TestClient(_make_app(db_path=db, scheduler=sched))
    r = client.get("/probe-sched")
    assert r.status_code == 200
    assert r.json() == {"name": "FakeSched"}
