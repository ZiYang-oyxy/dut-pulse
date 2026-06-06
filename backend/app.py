"""FastAPI application entry point.

Factory `create_app(db_path, executor=None)` lets tests inject a tmp DB and
FakeSshExecutor. When `executor` is None the lifespan skips the Scheduler —
useful for schema-only / read-only tests.

Production entry: `app = create_app(<db>)` at module bottom; the systemd unit
in plan-06 will replace this with a wrapper that injects AsyncSshExecutor.
"""

from __future__ import annotations

import logging
import os
import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from backend.api.hosts import router as hosts_router
from backend.api.settings import router as settings_router
from backend.api.summary import router as summary_router
from backend.db import init_db
from backend.scheduler import Scheduler
from backend.ssh_runner import SshExecutor
from backend.version import __version__

log = logging.getLogger(__name__)


def _new_trace_id() -> str:
    return secrets.token_hex(4)


def _make_lifespan(db_path: str, executor: SshExecutor | None):
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        init_db(db_path).close()

        sched: Scheduler | None = None
        if executor is not None:
            sched = Scheduler(db_path, executor)
            await sched.start()
            app.state.scheduler = sched
            log.info("lifespan: scheduler started")

        try:
            yield
        finally:
            if sched is not None:
                await sched.shutdown()
                log.info("lifespan: scheduler shut down")

    return lifespan


def create_app(
    db_path: str | Path,
    *,
    executor: SshExecutor | None = None,
    static_dir: str | Path | None = None,
) -> FastAPI:
    db_path_str = str(db_path)
    app = FastAPI(
        title="DUT Pulse",
        version=__version__,
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
        lifespan=_make_lifespan(db_path_str, executor),
    )
    app.state.db_path = db_path_str

    app.include_router(summary_router)
    app.include_router(hosts_router)
    app.include_router(settings_router)

    @app.get("/health")
    def health() -> dict:
        return {"ok": True, "version": __version__}

    @app.exception_handler(StarletteHTTPException)
    async def _http_exc(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": exc.detail, "trace_id": _new_trace_id()},
        )

    @app.exception_handler(RequestValidationError)
    async def _validation_exc(request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={
                "error": "validation_error",
                "trace_id": _new_trace_id(),
                "details": exc.errors(),
            },
        )

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
        tid = _new_trace_id()
        log.exception("unhandled error trace_id=%s path=%s", tid, request.url.path)
        return JSONResponse(
            status_code=500,
            content={"error": "internal_error", "trace_id": tid},
        )

    # ---- static frontend (production) ----
    # 仅当 dist 目录有 index.html 才挂;dev 时通常没建过 → 跳过。
    # 必须放在最末,因为 StaticFiles(html=True) 会捕获所有未匹配路径。
    if static_dir is None:
        # 默认假设 backend/ 与 frontend/ 平级
        static_dir = Path(__file__).resolve().parent.parent / "frontend" / "dist"
    static_dir = Path(static_dir)
    index_file = static_dir / "index.html"
    if index_file.exists():
        from fastapi.responses import FileResponse
        from fastapi.staticfiles import StaticFiles

        # 静态资源放在 /assets 子路径下,index.html 单独挂在根。
        assets_dir = static_dir / "assets"
        if assets_dir.exists():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        # 顶层散件(favicon 等)走单独的目录 mount,但 html=False
        # 以免它捕获深路径。
        app.mount(
            "/_static",
            StaticFiles(directory=str(static_dir)),
            name="static_root",
        )

        @app.get("/favicon.svg", include_in_schema=False)
        async def _favicon() -> FileResponse:
            fav = static_dir / "favicon.svg"
            if fav.exists():
                return FileResponse(str(fav), media_type="image/svg+xml")
            # 兜底:返回内联 SVG
            return FileResponse(str(index_file))

        # SPA catch-all:任何未命中 API 的 GET 都返回 index.html,让前端路由接管。
        # 必须放在所有 API router 之后注册。
        @app.get("/{full_path:path}", include_in_schema=False)
        async def _spa_fallback(full_path: str) -> FileResponse:
            # /api/* /health 已被前面 router 命中,不会进到这里。
            # 仍保险起见,显式排除以防误配。
            if full_path.startswith(("api/", "health")):
                # 让上面的异常处理生成 404 JSON
                raise StarletteHTTPException(status_code=404, detail="Not Found")
            # /assets/xxx 由 StaticFiles 优先命中,这里不会到。
            return FileResponse(str(index_file), media_type="text/html")

        log.info("mounted SPA frontend at /  (dir=%s)", static_dir)
    else:
        log.info("frontend dist not found at %s — static mount skipped", static_dir)

    return app


_DEFAULT_DB_PATH = os.environ.get("DUT_PULSE_DB", "/var/lib/dut-pulse/db.sqlite")
app = create_app(_DEFAULT_DB_PATH)
