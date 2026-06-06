"""Collector — runs one aggregated SSH command per host, parses, classifies, persists.

`AGG_CMD` matches the script in spec §4.3. We deliberately do NOT read settings
inside this function; pass `config` snapshot so a tick is internally consistent.

Persistence is delegated to a `Repo` (sqlite or pg). For backward compatibility
the second positional persistence argument can also be a `sqlite3.Connection` —
in that case we transparently wrap it in a SqliteRepo-shim so the callers /
tests written before the Repo refactor keep working without changes.
"""

from __future__ import annotations

import asyncio
import logging
import sqlite3
import time
import traceback
from dataclasses import dataclass
from typing import Any

from backend import db as _db
from backend.models import HostOut, SampleIn, State
from backend.parser import ParsedSample, parse_all
from backend.ssh_runner import SshExecutor
from backend.state_engine import decide_state

log = logging.getLogger("dut_pulse.collector")

AGG_CMD: str = (
    'echo "===HOST==="; hostname; '
    'echo "===UPTIME==="; uptime; '
    'echo "===NPROC==="; nproc; '
    'echo "===WHO==="; who; '
    'echo "===W==="; w -h; '
    'echo "===DF==="; df -P /; '
    'echo "===MEM==="; free -m | head -2; '
    'echo "===LAST==="; last -F -n 200; '
    'echo "===PSF==="; '
    "ps -eo pid,ppid,stat,tty,user,pcpu,rss,comm --no-headers 2>/dev/null; "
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


class _ConnAsRepo:
    """Adapter: makes a raw sqlite3.Connection look like the Repo subset that
    collector needs. Same semantics as the original direct db.py calls — every
    write commits immediately (db.py functions default commit=True).

    Only methods touched by collector are implemented. This is intentionally
    private to backend.collector — callers wanting a real Repo should use
    SqliteRepo / PgRepo from backend.repo.
    """

    __slots__ = ("conn",)

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    async def latest_sample(self, host_id: int):  # type: ignore[no-untyped-def]
        return _db.latest_sample(self.conn, host_id)

    async def latest_login_ts(self, host_id: int) -> int | None:
        return _db.latest_login_ts(self.conn, host_id)

    async def insert_sample(self, host_id: int, s: SampleIn) -> int:
        # commit=False; sample_one's caller (sample_many or single) commits
        # at the end. Single-call sample_one explicitly commits below.
        return _db.insert_sample(self.conn, host_id, s, commit=False)

    async def upsert_host_latest(self, host_id: int, **fields: Any) -> None:
        fields.pop("commit", None)
        _db.upsert_host_latest(self.conn, host_id, commit=False, **fields)

    async def record_state_change(
        self,
        host_id: int,
        ts: int,
        from_state: str | None,
        to_state: str,
        who: str | None = None,
    ) -> int:
        return _db.record_state_change(
            self.conn, host_id, ts, from_state, to_state, who, commit=False
        )

    async def upsert_session(
        self,
        host_id: int,
        user: str,
        from_ip: str | None,
        tty: str | None,
        login_ts: int,
        logout_ts: int | None,
    ) -> None:
        _db.upsert_session(
            self.conn, host_id, user, from_ip, tty, login_ts, logout_ts,
            commit=False,
        )

    async def upsert_boot(self, host_id: int, boot_ts: int) -> None:
        _db.upsert_boot(self.conn, host_id, boot_ts, commit=False)


def _looks_like_sqlite_conn(obj: Any) -> bool:
    """Quack-test for sqlite Connection or any wrapper around one."""
    if isinstance(obj, sqlite3.Connection):
        return True
    # Test wrappers (e.g. CommitCountingConn) usually delegate via __getattr__
    # and expose `.execute` + `.commit` like a Connection. Probe execute() —
    # presence of both methods is a strong signal we're in legacy land.
    if hasattr(obj, "execute") and hasattr(obj, "commit") and not hasattr(
        obj, "insert_sample"
    ):
        return True
    return False


def _coerce_repo(repo_or_conn: Any):  # type: ignore[no-untyped-def]
    """Accept Repo or sqlite3.Connection (or wrapper); return Repo-shaped."""
    if _looks_like_sqlite_conn(repo_or_conn):
        return _ConnAsRepo(repo_or_conn)
    return repo_or_conn


async def _sample_one_inner(
    host: HostOut,
    executor: SshExecutor,
    repo: Any,
    config: dict[str, Any],
    *,
    now: int | None,
) -> SampleResult:
    """Runs the full sample flow against an already-coerced Repo. Does NOT
    commit a legacy sqlite Connection — the public wrappers (sample_one /
    sample_many) decide when to commit.
    """
    ts = int(now if now is not None else time.time())
    timeout = float(config.get("ssh_timeout_sec", 8))

    raw = ""
    error: str | None = None
    reachable = True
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
        except (ConnectionError, OSError) as e:
            reachable = False
            error = f"ssh error: {type(e).__name__}: {e}"
        except Exception as e:  # noqa: BLE001 — collector must never raise
            reachable = False
            error = f"ssh unexpected: {type(e).__name__}: {e}"
        else:
            if r.exit_code != 0:
                reachable = False
                error = f"exit={r.exit_code}; {_stderr_preview(r.stderr)}"
            raw = r.stdout

        try:
            parsed = parse_all(raw)
        except Exception as e:  # noqa: BLE001
            log.exception("parse_all crashed for %s", host.ssh_target)
            reachable = False
            error = (error or "") + f" | parse crash: {e}"
            parsed = ParsedSample(
                hostname=None,
                load_5m=None,
                nproc=None,
                load_ratio=None,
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
        )

        sample = SampleIn(
            ts=ts,
            reachable=reachable,
            state=decision.state,
            load_5m=parsed.load_5m,
            nproc=parsed.nproc,
            load_ratio=parsed.load_ratio,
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
    repo_or_conn: Any,
    config: dict[str, Any],
    *,
    now: int | None = None,
    commit: bool = True,
) -> SampleResult:
    """Sample one host. Single-call commit policy:
    - Real Repo (PgRepo/SqliteRepo): commit is repo-internal; `commit` arg ignored.
    - Raw sqlite3.Connection (legacy): inner writes use commit=False; this
      wrapper commits once at the end iff `commit=True` (default), matching
      the historical contract that single sample_one calls land durably.
    """
    repo = _coerce_repo(repo_or_conn)
    res = await _sample_one_inner(host, executor, repo, config, now=now)
    if commit and _looks_like_sqlite_conn(repo_or_conn):
        repo_or_conn.commit()
    return res


async def sample_many(
    hosts: list[HostOut],
    executor: SshExecutor,
    repo_or_conn: Any,
    config: dict[str, Any],
    *,
    now: int | None = None,
) -> list[SampleResult]:
    """Sample many hosts concurrently. For a raw sqlite3.Connection we keep
    the legacy single-trailing-commit optimization (writes during fan-out are
    commit=False, then one conn.commit() at the end). For a real Repo each
    write commits via the repo on its own.
    """
    repo = _coerce_repo(repo_or_conn)
    sem = asyncio.Semaphore(int(config.get("ssh_concurrency", 16)))

    async def _one(h: HostOut) -> SampleResult:
        async with sem:
            return await _sample_one_inner(h, executor, repo, config, now=now)

    results = list(await asyncio.gather(*[_one(h) for h in hosts]))
    if _looks_like_sqlite_conn(repo_or_conn):
        repo_or_conn.commit()
    return results
