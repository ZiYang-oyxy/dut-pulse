"""GET / PATCH /api/settings."""

from __future__ import annotations

import sqlite3
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException

from backend.db import get_all_settings, update_settings
from backend.deps import get_conn

router = APIRouter(prefix="/api/settings", tags=["settings"])


@router.get("")
def read_settings(conn: sqlite3.Connection = Depends(get_conn)) -> dict[str, Any]:  # noqa: B008
    return get_all_settings(conn)


@router.patch("")
def patch_settings(
    body: dict[str, Any] = Body(default_factory=dict),  # noqa: B008
    conn: sqlite3.Connection = Depends(get_conn),  # noqa: B008
) -> dict[str, Any]:
    if not body:
        raise HTTPException(status_code=422, detail="empty patch body")
    try:
        return update_settings(conn, body)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
