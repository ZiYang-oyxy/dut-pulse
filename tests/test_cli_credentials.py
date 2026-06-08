from __future__ import annotations

import argparse
import asyncio
import io
import json
from collections.abc import Awaitable
from typing import Any, TypeVar

from cryptography.fernet import Fernet

from backend.cli import build_parser, cmd_delete_credential, cmd_set_credential, cmd_show_credential
from backend.credentials import decrypt_secret
from backend.models import HostIn
from backend.repo import make_repo

T = TypeVar("T")


def _args(**overrides: object) -> argparse.Namespace:
    values: dict[str, object] = {
        "dsn": None,
        "host": "root@192.0.2.6",
        "user": "root",
        "password_stdin": False,
    }
    values.update(overrides)
    return argparse.Namespace(**values)


def run_async(coro: Awaitable[T]) -> T:
    return asyncio.run(coro)


async def _truncate(repo: Any) -> None:
    async with repo.pool.acquire() as c:
        await c.execute(
            "TRUNCATE hosts, samples, host_latest, state_changes, sessions, "
            "boots, settings RESTART IDENTITY CASCADE"
        )


async def _add_host(pg_dsn: str, ssh_target: str = "root@192.0.2.6") -> Any:
    repo = make_repo(pg_dsn)
    await repo.init()
    try:
        await _truncate(repo)
        return await repo.add_host(HostIn(hostname="emu", ssh_target=ssh_target))
    finally:
        await repo.close()


async def _add_credential(pg_dsn: str, *, now: int | None = None) -> tuple[Any, Any]:
    repo = make_repo(pg_dsn)
    await repo.init()
    try:
        await _truncate(repo)
        host = await repo.add_host(HostIn(hostname="emu", ssh_target="root@192.0.2.6"))
        saved = await repo.upsert_host_credential(
            host.id,
            auth_type="password",
            username="dut",
            secret_enc="encrypted-token",
            now=now,
        )
        return host, saved
    finally:
        await repo.close()


async def _get_credential(pg_dsn: str, host_id: int) -> Any:
    repo = make_repo(pg_dsn)
    await repo.init()
    try:
        return await repo.get_host_credential(host_id)
    finally:
        await repo.close()


def test_set_credential_parser_accepts_documented_user_flag() -> None:
    args = build_parser().parse_args(
        ["set-credential", "root@h", "--user", "root", "--password-stdin"]
    )

    assert args.host == "root@h"
    assert args.user == "root"
    assert args.password_stdin is True
    assert not hasattr(args, "username")


def test_set_credential_reads_password_from_stdin_and_prints_safe_metadata(
    pg_dsn: str, monkeypatch, capsys
) -> None:
    key = Fernet.generate_key().decode()
    monkeypatch.setenv("DUT_PULSE_SECRET_KEY", key)
    monkeypatch.setattr("sys.stdin", io.StringIO("emu-secret\n"))
    host = run_async(_add_host(pg_dsn))

    assert cmd_set_credential(_args(dsn=pg_dsn, password_stdin=True)) == 0

    out = capsys.readouterr().out
    payload = json.loads(out)
    assert payload == {
        "host_id": host.id,
        "auth_type": "password",
        "username": "root",
        "created_at": payload["created_at"],
        "updated_at": payload["updated_at"],
        "last_used_at": None,
        "last_error": None,
    }
    assert "emu-secret" not in out
    assert "secret_enc" not in out

    saved = run_async(_get_credential(pg_dsn, host.id))
    assert saved is not None
    assert saved.secret_enc != "emu-secret"
    assert decrypt_secret(saved.secret_enc, key) == "emu-secret"


def test_show_credential_prints_safe_metadata(pg_dsn: str, monkeypatch, capsys) -> None:
    key = Fernet.generate_key().decode()
    monkeypatch.setenv("DUT_PULSE_SECRET_KEY", key)
    host, saved = run_async(_add_credential(pg_dsn, now=1_700_000_000))

    assert cmd_show_credential(_args(dsn=pg_dsn, host=str(host.id))) == 0

    out = capsys.readouterr().out
    payload = json.loads(out)
    assert payload == {
        "host_id": host.id,
        "auth_type": "password",
        "username": "dut",
        "created_at": saved.created_at,
        "updated_at": saved.updated_at,
        "last_used_at": None,
        "last_error": None,
    }
    assert "encrypted-token" not in out
    assert "secret_enc" not in out


def test_delete_credential_deletes_stored_credential(pg_dsn: str, capsys) -> None:
    host, _ = run_async(_add_credential(pg_dsn))

    assert cmd_delete_credential(_args(dsn=pg_dsn, host="root@192.0.2.6")) == 0

    out = capsys.readouterr().out
    assert json.loads(out) == {"host_id": host.id, "deleted": True}
    assert "encrypted-token" not in out
    assert "secret_enc" not in out
    assert run_async(_get_credential(pg_dsn, host.id)) is None


def test_set_credential_requires_password_stdin(pg_dsn: str, monkeypatch, capsys) -> None:
    monkeypatch.setenv("DUT_PULSE_SECRET_KEY", Fernet.generate_key().decode())
    run_async(_add_host(pg_dsn))

    assert cmd_set_credential(_args(dsn=pg_dsn, password_stdin=False)) == 2

    captured = capsys.readouterr()
    assert "--password-stdin is required" in captured.err


def test_set_credential_rejects_empty_stdin(pg_dsn: str, monkeypatch, capsys) -> None:
    monkeypatch.setenv("DUT_PULSE_SECRET_KEY", Fernet.generate_key().decode())
    monkeypatch.setattr("sys.stdin", io.StringIO("\n"))
    run_async(_add_host(pg_dsn))

    assert cmd_set_credential(_args(dsn=pg_dsn, password_stdin=True)) == 2

    captured = capsys.readouterr()
    assert "password from stdin is empty" in captured.err


def test_set_credential_requires_secret_key(pg_dsn: str, monkeypatch, capsys) -> None:
    monkeypatch.delenv("DUT_PULSE_SECRET_KEY", raising=False)
    monkeypatch.setattr("sys.stdin", io.StringIO("emu-secret\n"))
    run_async(_add_host(pg_dsn))

    assert cmd_set_credential(_args(dsn=pg_dsn, password_stdin=True)) == 2

    captured = capsys.readouterr()
    assert "DUT_PULSE_SECRET_KEY not set" in captured.err
    assert "emu-secret" not in captured.err
