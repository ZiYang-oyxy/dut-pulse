"""PgRepo 端到端验证 —— 通过 conftest 的 pg_dsn fixture 拿 DSN。"""

from __future__ import annotations

from backend.models import HostCredentialPublic, HostIn, HostPatch, SampleIn
from backend.repo import make_repo
from backend.repo.repo import PgRepo


async def test_make_repo_returns_pg(pg_dsn: str) -> None:
    repo = make_repo(pg_dsn)
    assert isinstance(repo, PgRepo)
    await repo.init()
    await repo.close()


def test_make_repo_rejects_unsupported_scheme() -> None:
    import pytest

    with pytest.raises(ValueError, match="unsupported DSN scheme"):
        make_repo("sqlite:///x.db")


async def test_full_roundtrip(pg_repo) -> None:
    repo: PgRepo = pg_repo

    # ---- hosts CRUD ----
    h = await repo.add_host(HostIn(hostname="h1", ssh_target="root@h1", tags=["prod", "lab"]))
    assert h.id > 0 and h.hostname == "h1"
    assert sorted(h.tags) == ["lab", "prod"]
    assert (await repo.get_host(h.id)) is not None
    g = await repo.get_host_by_target("root@h1")
    assert g is not None and g.id == h.id
    assert len(await repo.list_hosts()) == 1
    h2 = await repo.update_host(h.id, HostPatch(category="lab1"))
    assert h2 is not None and h2.category == "lab1"

    # ---- samples ----
    sid = await repo.insert_sample(
        h.id,
        SampleIn(
            ts=1_700_000_000,
            reachable=True,
            state="FREE",
            load_5m=0.5,
            nproc=8,
            reasons=["idle"],
        ),
    )
    assert sid > 0
    last = await repo.latest_sample(h.id)
    assert last is not None and last.state == "FREE" and last.reasons == ["idle"]

    # ---- host_latest ----
    await repo.upsert_host_latest(
        h.id,
        ts=1_700_000_000,
        state="FREE",
        reachable=True,
        load_5m=0.5,
        nproc=8,
        load_ratio=0.0625,
        disk_root_pct=10,
        mem_used_pct=20.0,
        active_users=0,
        min_idle_sec=None,
        top_user=None,
        top_user_from=None,
    )
    m = await repo.get_host_latest_map([h.id])
    assert m[h.id]["state"] == "FREE"
    await repo.upsert_host_latest(
        h.id,
        ts=1_700_000_100,
        state="OCCUPIED",
        reachable=True,
        load_5m=1.0,
        nproc=8,
        load_ratio=0.125,
        disk_root_pct=10,
        mem_used_pct=20.0,
        active_users=1,
        min_idle_sec=10,
        top_user="alice",
        top_user_from="1.2.3.4",
    )
    m = await repo.get_host_latest_map([h.id])
    assert m[h.id]["state"] == "OCCUPIED" and m[h.id]["top_user"] == "alice"

    # ---- state changes ----
    cid = await repo.record_state_change(h.id, 1_700_000_100, "FREE", "OCCUPIED", who="alice")
    assert cid > 0

    # ---- sessions ----
    await repo.upsert_session(h.id, "alice", "1.2.3.4", "pts/0", 1_699_999_900, None)
    assert (await repo.latest_login_ts(h.id)) == 1_699_999_900
    closed = await repo.mark_open_sessions_closed(h.id, 1_700_000_200)
    assert closed == 1

    # ---- boots (幂等) ----
    await repo.upsert_boot(h.id, 1_699_999_500)
    await repo.upsert_boot(h.id, 1_699_999_500)

    # ---- settings ----
    s0 = await repo.get_all_settings()
    assert "retention_days" in s0
    s1 = await repo.update_settings({"retention_days": 30})
    assert s1["retention_days"] == 30

    # ---- delete cascades ----
    assert await repo.delete_host(h.id) is True
    assert (await repo.get_host(h.id)) is None


async def test_host_credentials_crud(pg_repo) -> None:
    repo: PgRepo = pg_repo
    h = await repo.add_host(HostIn(hostname="emu", ssh_target="root@192.0.2.1"))

    assert "secret_enc" not in HostCredentialPublic.model_fields

    assert await repo.get_host_credential(h.id) is None

    saved = await repo.upsert_host_credential(
        h.id,
        auth_type="password",
        username="root",
        secret_enc="encrypted-token",
        now=1_700_000_000,
    )
    assert saved.host_id == h.id
    assert saved.auth_type == "password"
    assert saved.username == "root"
    assert saved.secret_enc == "encrypted-token"
    assert saved.last_used_at is None
    assert saved.last_error is None

    loaded = await repo.get_host_credential(h.id)
    assert loaded is not None
    assert loaded.secret_enc == "encrypted-token"

    await repo.mark_credential_used(h.id, now=1_700_000_100)
    loaded = await repo.get_host_credential(h.id)
    assert loaded is not None
    assert loaded.last_used_at == 1_700_000_100
    assert loaded.last_error is None

    await repo.mark_credential_error(
        h.id,
        "password=emu@123 sshpass -p emu@123 failed",
        now=1_700_000_200,
    )
    loaded = await repo.get_host_credential(h.id)
    assert loaded is not None
    assert loaded.last_error is not None
    assert "emu@123" not in loaded.last_error
    assert "password=***" in loaded.last_error
    assert "sshpass -p ***" in loaded.last_error

    assert await repo.delete_host_credential(h.id) is True
    assert await repo.delete_host_credential(h.id) is False
    assert await repo.get_host_credential(h.id) is None
