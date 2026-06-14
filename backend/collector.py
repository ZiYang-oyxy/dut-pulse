"""Collector — runs one aggregated SSH command per host, parses, classifies, persists.

`AGG_CMD` matches the script in spec §4.3. We deliberately do NOT read settings
inside this function; pass `config` snapshot so a tick is internally consistent.

Persistence is delegated to a `Repo` (PgRepo).
"""

from __future__ import annotations

import asyncio
import logging
import shlex
import time
import traceback
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from backend.credentials import CredentialKeyMissing, decrypt_secret, load_secret_key, redact_error
from backend.models import HostOut, SampleIn, State
from backend.parser import ParsedSample, parse_all
from backend.repo import Repo
from backend.ssh_runner import SshExecutor, parse_target
from backend.state_engine import decide_state

log = logging.getLogger("dut_pulse.collector")

AGG_CMD: str = (
    'echo "===HOST==="; hostname; '
    'echo "===UPTIME==="; uptime; '
    'echo "===NPROC==="; nproc; '
    'echo "===CPU==="; '
    "grep '^cpu ' /proc/stat; sleep 1; grep '^cpu ' /proc/stat; "
    'echo "===WHO==="; who; '
    'echo "===W==="; w -h; '
    'echo "===DF==="; df -P /; '
    'echo "===MEM==="; free -m | head -2; '
    'echo "===LAST==="; last -F -n 200; '
    'echo "===PSF==="; '
    "ps -eo pid,ppid,stat,tty,user,pcpu,rss,comm --no-headers 2>/dev/null; "
    'echo "===SSHD_CONN==="; '
    "ss -tnp state established '( sport = :22 )' 2>/dev/null || true; "
    'echo "===SSH_CONNECTION==="; printf "%s\\n" "$SSH_CONNECTION"; '
    'echo "===TMUX==="; '
    '{ tmux ls 2>/dev/null; screen -ls 2>/dev/null | grep -E "Detached|Attached"; } || true; '
    'echo "===END==="'
)


@dataclass(slots=True)
class SampleResult:
    host_id: int
    state: State
    stale: bool
    sample_id: int
    reasons: list[str]
    error: str | None


def _stderr_preview(s: str, limit: int = 200) -> str:
    s = (s or "").strip().replace("\n", " | ")
    return s[:limit]


# 鉴权失败的异常类名(asyncssh.PermissionDenied / 内建 PermissionError)。
# 按类名匹配,不硬 import asyncssh —— FakeSshExecutor 注入同名异常即可命中。
_AUTH_ERROR_NAMES: frozenset[str] = frozenset({"PermissionDenied", "PermissionError"})


def _is_auth_error(e: BaseException) -> bool:
    return any(c.__name__ in _AUTH_ERROR_NAMES for c in type(e).__mro__)


def _target_with_username(target: str, username: str) -> str:
    _, host, port = parse_target(target)
    suffix = host if port == 22 else f"{host}:{port}"
    return f"{username}@{suffix}"


def _password_fallback_command() -> tuple[str, str | None]:
    public_key_path = Path.home() / ".ssh" / "id_rsa.pub"
    try:
        public_key = public_key_path.read_text().strip()
    except FileNotFoundError:
        return AGG_CMD, "public key install skipped: id_rsa.pub not found"
    except OSError as e:
        return AGG_CMD, f"public key install skipped: {type(e).__name__}"
    if not public_key:
        return AGG_CMD, "public key install skipped: empty public key"

    quoted_key = shlex.quote(public_key)
    install_cmd = (
        "mkdir -p ~/.ssh; "
        "chmod 700 ~/.ssh; "
        "touch ~/.ssh/authorized_keys; "
        f"grep -qxF -- {quoted_key} ~/.ssh/authorized_keys || "
        f"printf '%s\\n' {quoted_key} >> ~/.ssh/authorized_keys; "
        "chmod 600 ~/.ssh/authorized_keys"
    )
    return f"{install_cmd}; {AGG_CMD}", None


async def _try_password_fallback(
    host: HostOut,
    executor: SshExecutor,
    repo: Repo,
    *,
    timeout: float,
    now: int,
) -> str | None:
    credential = await repo.get_host_credential(host.id)
    if credential is None or credential.auth_type != "password":
        return None

    try:
        password = decrypt_secret(credential.secret_enc, load_secret_key())
        fallback_target = _target_with_username(host.ssh_target, credential.username)
        command, key_install_error = _password_fallback_command()
        r = await asyncio.wait_for(
            executor.run_with_password(
                fallback_target,
                command,
                password=password,
                timeout=timeout,
                jump_target=host.jump_target,
            ),
            timeout=timeout + 1.0,
        )
        if r.exit_code != 0:
            raise PermissionError(f"exit={r.exit_code}; {_stderr_preview(r.stderr)}")
    except Exception as e:  # noqa: BLE001 - fallback failure preserves AUTHFAIL sample
        if isinstance(e, CredentialKeyMissing):
            msg = str(e)
        else:
            msg = f"{type(e).__name__}: {e}"
        await repo.mark_credential_error(host.id, redact_error(msg), now=now)
        return None

    await repo.mark_credential_used(host.id, now=now)
    if key_install_error is not None:
        await repo.mark_credential_error(host.id, redact_error(key_install_error), now=now)
    return r.stdout


async def _sample_one_inner(
    host: HostOut,
    executor: SshExecutor,
    repo: Repo,
    config: dict[str, Any],
    *,
    now: int | None,
) -> SampleResult:
    ts = int(now if now is not None else time.time())
    timeout = float(config.get("ssh_timeout_sec", 8))

    raw = ""
    error: str | None = None
    reachable = True
    auth_failed = False
    try:
        try:
            r = await asyncio.wait_for(
                executor.run(
                    host.ssh_target,
                    AGG_CMD,
                    timeout=timeout,
                    jump_target=host.jump_target,
                ),
                timeout=timeout + 1.0,
            )
        except TimeoutError:
            reachable = False
            error = f"ssh timeout > {timeout}s"
        except Exception as e:  # noqa: BLE001 — collector must never raise
            reachable = False
            # 鉴权失败(密钥/账号问题)区别于网络失联:SSH 通但登录被拒。
            # 按类名匹配,不硬依赖 asyncssh,便于 FakeSshExecutor 注入。
            if _is_auth_error(e):
                auth_failed = True
                error = f"ssh auth: {type(e).__name__}: {e}"
            elif isinstance(e, (ConnectionError, OSError)):
                error = f"ssh error: {type(e).__name__}: {e}"
            else:
                error = f"ssh unexpected: {type(e).__name__}: {e}"
        else:
            if r.exit_code != 0:
                reachable = False
                error = f"exit={r.exit_code}; {_stderr_preview(r.stderr)}"
            raw = r.stdout

        if auth_failed:
            fallback_raw = await _try_password_fallback(
                host, executor, repo, timeout=timeout, now=ts
            )
            if fallback_raw is not None:
                raw = fallback_raw
                error = None
                reachable = True
                auth_failed = False

        try:
            parsed = parse_all(
                raw,
                cpu_pct_thr=float(config.get("user_proc_cpu_pct", 10.0)),
                rss_mib_thr=float(config.get("user_proc_rss_mib", 1024.0)),
                ignored_ssh_source_ips=set(config.get("collector_ignore_source_ips") or ()),
            )
        except Exception as e:  # noqa: BLE001
            log.exception("parse_all crashed for %s", host.ssh_target)
            reachable = False
            error = (error or "") + f" | parse crash: {e}"
            parsed = ParsedSample(
                hostname=None,
                load_5m=None,
                nproc=None,
                load_ratio=None,
                cpu_idle_pct=None,
                disk_root_pct=None,
                mem_used_pct=None,
                active_users=0,
                min_idle_sec=None,
                top_user=None,
                top_user_from=None,
                sessions=[],
                raw_excerpt=raw[:4096],
                errors=["parse crash"],
            )

        last_login_persisted = await repo.latest_login_ts(host.id)
        max_in_parsed = max((s.login_ts for s in parsed.sessions), default=None)
        last_login_for_decision = last_login_persisted
        if max_in_parsed is not None and (
            last_login_persisted is None or max_in_parsed > last_login_persisted
        ):
            last_login_for_decision = max_in_parsed

        decision = decide_state(
            parsed,
            config=config,
            last_login_ts=last_login_for_decision,
            now=ts,
            reachable=reachable,
            auth_failed=auth_failed,
        )

        sample = SampleIn(
            ts=ts,
            reachable=reachable,
            state=decision.state,
            load_5m=parsed.load_5m,
            nproc=parsed.nproc,
            load_ratio=parsed.load_ratio,
            cpu_idle_pct=parsed.cpu_idle_pct,
            mem_used_pct=parsed.mem_used_pct,
            disk_root_pct=parsed.disk_root_pct,
            active_users=parsed.active_users,
            min_idle_sec=parsed.min_idle_sec,
            top_user=parsed.top_user,
            top_user_from=parsed.top_user_from,
            raw_excerpt=parsed.raw_excerpt or None,
            error=(error or None) if not reachable else None,
            reasons=decision.reasons,
        )

        prev = await repo.latest_sample(host.id)
        sample_id = await repo.insert_sample(host.id, sample)
        await repo.upsert_host_latest(
            host.id,
            ts=ts,
            state=decision.state,
            reachable=reachable,
            load_5m=parsed.load_5m,
            nproc=parsed.nproc,
            load_ratio=parsed.load_ratio,
            cpu_idle_pct=parsed.cpu_idle_pct,
            disk_root_pct=parsed.disk_root_pct,
            mem_used_pct=parsed.mem_used_pct,
            active_users=parsed.active_users,
            min_idle_sec=parsed.min_idle_sec,
            top_user=parsed.top_user,
            top_user_from=parsed.top_user_from,
        )

        if prev is None or prev.state != decision.state:
            await repo.record_state_change(
                host.id,
                ts,
                from_state=None if prev is None else prev.state,
                to_state=decision.state,
                who=parsed.top_user,
            )

        for s in parsed.sessions:
            await repo.upsert_session(
                host.id,
                user=s.user,
                from_ip=s.from_ip,
                tty=s.tty,
                login_ts=s.login_ts,
                logout_ts=s.logout_ts,
            )

        for b in parsed.boots:
            await repo.upsert_boot(host.id, b.boot_ts)

        return SampleResult(
            host_id=host.id,
            state=decision.state,
            stale=decision.stale,
            sample_id=sample_id,
            reasons=decision.reasons,
            error=error,
        )

    except Exception as e:  # noqa: BLE001 — last-line guarantee
        log.error(
            "sample_one fatal for %s: %s\n%s",
            host.ssh_target,
            e,
            traceback.format_exc(),
        )
        sample = SampleIn(
            ts=ts,
            reachable=False,
            state="UNREACH",
            error=f"fatal: {e}",
            reasons=[f"fatal: {e}"],
        )
        sid = await repo.insert_sample(host.id, sample)
        await repo.upsert_host_latest(
            host.id,
            ts=ts,
            state="UNREACH",
            reachable=False,
            load_5m=None,
            nproc=None,
            load_ratio=None,
            disk_root_pct=None,
            mem_used_pct=None,
            active_users=None,
            min_idle_sec=None,
            top_user=None,
            top_user_from=None,
        )
        return SampleResult(
            host_id=host.id,
            state="UNREACH",
            stale=False,
            sample_id=sid,
            reasons=[f"fatal: {e}"],
            error=str(e),
        )


async def sample_one(
    host: HostOut,
    executor: SshExecutor,
    repo: Repo,
    config: dict[str, Any],
    *,
    now: int | None = None,
) -> SampleResult:
    """Sample one host. Repo 内部自动 commit。"""
    return await _sample_one_inner(host, executor, repo, config, now=now)


async def sample_many(
    hosts: list[HostOut],
    executor: SshExecutor,
    repo: Repo,
    config: dict[str, Any],
    *,
    now: int | None = None,
) -> list[SampleResult]:
    """Sample many hosts concurrently. Repo 内部自动 commit。"""
    sem = asyncio.Semaphore(int(config.get("ssh_concurrency", 16)))

    async def _one(h: HostOut) -> SampleResult:
        async with sem:
            return await _sample_one_inner(h, executor, repo, config, now=now)

    return list(await asyncio.gather(*[_one(h) for h in hosts]))
