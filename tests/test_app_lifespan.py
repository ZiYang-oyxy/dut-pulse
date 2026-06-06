"""create_app + lifespan + global exception handling."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from backend.app import create_app
from backend.db import init_db
from backend.ssh_runner import FakeSshExecutor


def test_no_executor_no_scheduler(tmp_path: Path) -> None:
    db = tmp_path / "db.sqlite"
    init_db(db).close()
    app = create_app(db, static_dir=tmp_path / "no-static")
    with TestClient(app) as c:
        r = c.get("/health")
        assert r.status_code == 200
        assert getattr(app.state, "scheduler", None) is None


def test_with_executor_starts_and_stops_scheduler(tmp_path: Path) -> None:
    db = tmp_path / "db.sqlite"
    init_db(db).close()
    fx = FakeSshExecutor()
    app = create_app(db, executor=fx)
    with TestClient(app) as c:
        r = c.get("/health")
        assert r.status_code == 200
        sched = app.state.scheduler
        assert sched is not None
        assert sched._started is True  # noqa: SLF001
    assert app.state.scheduler._started is False  # noqa: SLF001


def test_unhandled_exception_returns_500_with_trace_id(tmp_path: Path) -> None:
    db = tmp_path / "db.sqlite"
    init_db(db).close()
    app = create_app(db, static_dir=tmp_path / "no-static")

    @app.get("/boom")
    def boom() -> dict:
        raise RuntimeError("kaboom")

    with TestClient(app, raise_server_exceptions=False) as c:
        r = c.get("/boom")
    assert r.status_code == 500
    body = r.json()
    assert body["error"] == "internal_error"
    assert isinstance(body["trace_id"], str) and len(body["trace_id"]) == 8


def test_http_exception_passes_through(tmp_path: Path) -> None:
    from fastapi import HTTPException

    db = tmp_path / "db.sqlite"
    init_db(db).close()
    app = create_app(db, static_dir=tmp_path / "no-static")

    @app.get("/missing")
    def missing() -> dict:
        raise HTTPException(status_code=404, detail="nope")

    with TestClient(app) as c:
        r = c.get("/missing")
    assert r.status_code == 404
    body = r.json()
    assert body["error"] == "nope"
    assert "trace_id" in body


def test_validation_error_returns_422(tmp_path: Path) -> None:
    db = tmp_path / "db.sqlite"
    init_db(db).close()
    app = create_app(db, static_dir=tmp_path / "no-static")

    from pydantic import BaseModel

    class Body(BaseModel):
        x: int

    @app.post("/v")
    def v(body: Body) -> dict:
        return {"x": body.x}

    with TestClient(app) as c:
        r = c.post("/v", json={"x": "not-int"})
    assert r.status_code == 422
    body = r.json()
    assert body["error"] == "validation_error"
    assert "trace_id" in body
