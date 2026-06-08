from __future__ import annotations

from cryptography.fernet import Fernet

from backend.collector import AGG_CMD, sample_one
from backend.credentials import encrypt_secret
from backend.models import HostCredential, HostOut, SampleIn, SampleRow
from backend.ssh_runner import FakeSshExecutor


class PermissionDenied(Exception):
    pass


RAW_FREE = """\
===HOST===
lab-free
===UPTIME===
 14:28:12 up 50 min,  0 users,  load average: 0.10, 0.10, 0.10
===NPROC===
8
===WHO===
===W===
===DF===
Filesystem     1024-blocks Used Available Capacity Mounted on
/dev/root          1000000 1000    999000       1% /
===MEM===
              total        used        free      shared  buff/cache   available
Mem:           1000         100         900           0           0         900
===LAST===
===PSF===
===TMUX===
===END===
"""


CONFIG = {
    "ssh_timeout_sec": 3,
    "load_busy_thr": 0.5,
    "load_busy_min": 4.0,
    "active_idle_min": 30,
    "stale_days": 7,
}


class MemoryRepo:
    def __init__(self, credential: HostCredential | None = None) -> None:
        self.credential = credential
        self.samples: list[SampleIn] = []
        self.used = False
        self.errors: list[str] = []
        self.latest_fields: dict[str, object] | None = None

    async def latest_login_ts(self, host_id: int) -> int | None:
        return None

    async def latest_sample(self, host_id: int) -> SampleRow | None:
        return None

    async def insert_sample(self, host_id: int, s: SampleIn) -> int:
        self.samples.append(s)
        return len(self.samples)

    async def upsert_host_latest(self, host_id: int, **fields: object) -> None:
        self.latest_fields = fields

    async def record_state_change(
        self,
        host_id: int,
        ts: int,
        from_state: str | None,
        to_state: str,
        who: str | None = None,
    ) -> int:
        return 1

    async def upsert_session(
        self,
        host_id: int,
        user: str,
        from_ip: str | None,
        tty: str | None,
        login_ts: int,
        logout_ts: int | None,
    ) -> None:
        return None

    async def upsert_boot(self, host_id: int, boot_ts: int) -> None:
        return None

    async def get_host_credential(self, host_id: int) -> HostCredential | None:
        return self.credential

    async def mark_credential_used(self, host_id: int, *, now: int | None = None) -> None:
        self.used = True
        if self.credential is not None:
            self.credential.last_error = None

    async def mark_credential_error(
        self, host_id: int, error: str, *, now: int | None = None
    ) -> None:
        self.errors.append(error)
        if self.credential is not None:
            self.credential.last_error = error


def _host(ssh_target: str = "root@lab-free") -> HostOut:
    return HostOut(
        id=1,
        hostname="lab-free",
        ssh_target=ssh_target,
        jump_target=None,
        category=None,
        group_name=None,
        tags=[],
        enabled=True,
        notes=None,
        created_at=1,
        updated_at=1,
    )


def _credential(secret: str, key: str, username: str = "root") -> HostCredential:
    return HostCredential(
        host_id=1,
        auth_type="password",
        username=username,
        secret_enc=encrypt_secret(secret, key),
        created_at=1,
        updated_at=1,
    )


async def test_authfail_recovers_with_password_fallback(monkeypatch) -> None:
    key = Fernet.generate_key().decode()
    monkeypatch.setenv("DUT_PULSE_SECRET_KEY", key)
    repo = MemoryRepo(_credential("secret", key))
    executor = FakeSshExecutor(
        {"root@lab-free": PermissionDenied("public key denied")},
        password_responses={("root@lab-free", None, "secret"): (RAW_FREE, 0)},
    )

    result = await sample_one(_host(), executor, repo, CONFIG, now=1_700_000_000)

    assert executor.password_calls == [("root@lab-free", AGG_CMD, "***", 3.0, None)]
    assert result.state == "FREE"
    assert repo.samples[-1].state == "FREE"
    assert repo.samples[-1].reachable is True
    assert repo.samples[-1].error is None
    assert repo.used is True
    assert repo.errors == []


async def test_builtin_permission_error_triggers_password_fallback(monkeypatch) -> None:
    key = Fernet.generate_key().decode()
    monkeypatch.setenv("DUT_PULSE_SECRET_KEY", key)
    repo = MemoryRepo(_credential("secret", key))
    executor = FakeSshExecutor(
        {"root@lab-free": PermissionError("public key denied")},
        password_responses={("root@lab-free", None, "secret"): (RAW_FREE, 0)},
    )

    result = await sample_one(_host(), executor, repo, CONFIG, now=1_700_000_000)

    assert executor.password_calls == [("root@lab-free", AGG_CMD, "***", 3.0, None)]
    assert result.state == "FREE"
    assert repo.used is True
    assert repo.errors == []


async def test_password_fallback_uses_credential_username(monkeypatch) -> None:
    key = Fernet.generate_key().decode()
    monkeypatch.setenv("DUT_PULSE_SECRET_KEY", key)
    repo = MemoryRepo(_credential("secret", key, username="user"))
    executor = FakeSshExecutor(
        {"root@lab-free": PermissionDenied("public key denied")},
        password_responses={("user@lab-free", None, "secret"): (RAW_FREE, 0)},
    )

    result = await sample_one(_host("root@lab-free"), executor, repo, CONFIG, now=1_700_000_000)

    assert executor.password_calls == [("user@lab-free", AGG_CMD, "***", 3.0, None)]
    assert result.state == "FREE"
    assert repo.used is True
    assert repo.errors == []


async def test_authfail_with_credential_but_missing_secret_key_records_error(monkeypatch) -> None:
    key = Fernet.generate_key().decode()
    monkeypatch.delenv("DUT_PULSE_SECRET_KEY", raising=False)
    repo = MemoryRepo(_credential("secret", key))
    executor = FakeSshExecutor({"root@lab-free": PermissionDenied("public key denied")})

    result = await sample_one(_host(), executor, repo, CONFIG, now=1_700_000_000)

    assert executor.password_calls == []
    assert result.state == "AUTHFAIL"
    assert repo.samples[-1].state == "AUTHFAIL"
    assert repo.errors == ["DUT_PULSE_SECRET_KEY not set"]
    assert repo.used is False


async def test_password_fallback_failure_preserves_authfail_and_records_error(monkeypatch) -> None:
    key = Fernet.generate_key().decode()
    monkeypatch.setenv("DUT_PULSE_SECRET_KEY", key)
    repo = MemoryRepo(_credential("secret", key))
    executor = FakeSshExecutor({"root@lab-free": PermissionDenied("public key denied")})

    result = await sample_one(_host(), executor, repo, CONFIG, now=1_700_000_000)

    assert executor.password_calls == [("root@lab-free", AGG_CMD, "***", 3.0, None)]
    assert result.state == "AUTHFAIL"
    assert repo.samples[-1].state == "AUTHFAIL"
    assert repo.used is False
    assert repo.errors == ["PermissionError: password auth failed"]
