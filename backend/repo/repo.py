"""PgRepo: asyncpg 实现 Repo 协议。

约定:
* 表/字段对齐 backend/repo/schema.sql。
* tags / reasons_json / settings.value 存 JSONB,Python 端 dict/list。
* ts/login_ts/logout_ts/boot_ts/created_at/updated_at 都是 epoch 秒 (BIGINT)。
* 写不显式起事务,asyncpg 单 statement 自动提交;upsert 用 ON CONFLICT。
"""

from __future__ import annotations

import json
import time
from importlib import resources
from typing import Any

from backend.credentials import redact_error
from backend.models import HostCredential, HostIn, HostOut, HostPatch, SampleIn, SampleRow


def _load_schema() -> str:
    return (resources.files("backend.repo") / "schema.sql").read_text(encoding="utf-8")


def _row_to_host(row: Any) -> HostOut:
    tags_raw = row["tags"]
    if isinstance(tags_raw, str):
        tags = json.loads(tags_raw)
    else:
        tags = tags_raw or []
    return HostOut(
        id=row["id"],
        hostname=row["hostname"],
        ssh_target=row["ssh_target"],
        jump_target=row["jump_target"],
        category=row["category"],
        group_name=row["group_name"],
        tags=tags,
        enabled=bool(row["enabled"]),
        notes=row["notes"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _row_to_sample(row: Any) -> SampleRow:
    raw = row["reasons_json"]
    if isinstance(raw, str):
        reasons = json.loads(raw)
    else:
        reasons = raw or []
    return SampleRow(
        id=row["id"],
        host_id=row["host_id"],
        ts=row["ts"],
        reachable=bool(row["reachable"]),
        load_5m=row["load_5m"],
        nproc=row["nproc"],
        load_ratio=row["load_ratio"],
        cpu_idle_pct=row["cpu_idle_pct"],
        mem_used_pct=row["mem_used_pct"],
        disk_root_pct=row["disk_root_pct"],
        active_users=row["active_users"],
        min_idle_sec=row["min_idle_sec"],
        top_user=row["top_user"],
        top_user_from=row["top_user_from"],
        raw_excerpt=row["raw_excerpt"],
        state=row["state"],
        error=row["error"],
        reasons=reasons,
    )


def _row_to_credential(row: Any) -> HostCredential:
    return HostCredential(
        host_id=row["host_id"],
        auth_type=row["auth_type"],
        username=row["username"],
        secret_enc=row["secret_enc"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        last_used_at=row["last_used_at"],
        last_error=row["last_error"],
    )


class PgRepo:
    def __init__(self, dsn: str) -> None:
        # asyncpg 接 postgres:// 与 postgresql:// 都行,统一交给底层处理。
        self._dsn = dsn
        self._pool: Any = None  # asyncpg.Pool

    async def init(self) -> None:
        if self._pool is not None:
            return
        import asyncpg  # 延迟导入,SQLite-only 部署不需要

        self._pool = await asyncpg.create_pool(self._dsn, min_size=1, max_size=8)
        # 应用 schema (幂等)
        async with self._pool.acquire() as c:
            await c.execute(_load_schema())

    async def close(self) -> None:
        if self._pool is not None:
            await self._pool.close()
            self._pool = None

    @property
    def pool(self) -> Any:
        if self._pool is None:
            raise RuntimeError("PgRepo not initialized; call await repo.init()")
        return self._pool

    # ---------- hosts ----------
    async def add_host(self, host: HostIn, *, now: int | None = None) -> HostOut:
        ts = int(now if now is not None else time.time())
        async with self.pool.acquire() as c:
            row = await c.fetchrow(
                """
                INSERT INTO hosts(
                  hostname, ssh_target, jump_target, category, group_name,
                  tags, enabled, notes, created_at, updated_at
                ) VALUES ($1,$2,$3,$4,$5,$6::jsonb,$7,$8,$9,$10)
                RETURNING *
                """,
                host.hostname,
                host.ssh_target,
                host.jump_target,
                host.category,
                host.group_name,
                json.dumps(host.tags),
                host.enabled,
                host.notes,
                ts,
                ts,
            )
        return _row_to_host(row)

    async def get_host(self, host_id: int) -> HostOut | None:
        async with self.pool.acquire() as c:
            row = await c.fetchrow("SELECT * FROM hosts WHERE id=$1", host_id)
        return _row_to_host(row) if row else None

    async def get_host_by_target(self, ssh_target: str) -> HostOut | None:
        async with self.pool.acquire() as c:
            row = await c.fetchrow("SELECT * FROM hosts WHERE ssh_target=$1", ssh_target)
        return _row_to_host(row) if row else None

    async def list_hosts(self, *, enabled_only: bool = False) -> list[HostOut]:
        sql = "SELECT * FROM hosts"
        if enabled_only:
            sql += " WHERE enabled=TRUE"
        sql += " ORDER BY hostname"
        async with self.pool.acquire() as c:
            rows = await c.fetch(sql)
        return [_row_to_host(r) for r in rows]

    async def update_host(
        self, host_id: int, patch: HostPatch, *, now: int | None = None
    ) -> HostOut | None:
        fields = patch.model_dump(exclude_unset=True)
        if not fields:
            return await self.get_host(host_id)
        sets: list[str] = []
        args: list[Any] = []
        i = 1
        for k, v in fields.items():
            if k == "tags":
                sets.append(f"tags=${i}::jsonb")
                args.append(json.dumps(v))
            else:
                sets.append(f"{k}=${i}")
                args.append(v)
            i += 1
        sets.append(f"updated_at=${i}")
        args.append(int(now if now is not None else time.time()))
        i += 1
        args.append(host_id)
        async with self.pool.acquire() as c:
            await c.execute(f"UPDATE hosts SET {', '.join(sets)} WHERE id=${i}", *args)
        return await self.get_host(host_id)

    async def delete_host(self, host_id: int) -> bool:
        async with self.pool.acquire() as c:
            res = await c.execute("DELETE FROM hosts WHERE id=$1", host_id)
        # asyncpg execute 返回如 "DELETE 1"
        return res.endswith(" 1")

    # ---------- credentials ----------
    async def upsert_host_credential(
        self,
        host_id: int,
        *,
        auth_type: str,
        username: str,
        secret_enc: str,
        now: int | None = None,
    ) -> HostCredential:
        ts = int(now if now is not None else time.time())
        async with self.pool.acquire() as c:
            row = await c.fetchrow(
                """
                INSERT INTO host_credentials(
                  host_id, auth_type, username, secret_enc, created_at, updated_at
                ) VALUES ($1,$2,$3,$4,$5,$5)
                ON CONFLICT(host_id) DO UPDATE SET
                  auth_type=EXCLUDED.auth_type,
                  username=EXCLUDED.username,
                  secret_enc=EXCLUDED.secret_enc,
                  updated_at=EXCLUDED.updated_at,
                  last_error=NULL
                RETURNING *
                """,
                host_id,
                auth_type,
                username,
                secret_enc,
                ts,
            )
        return _row_to_credential(row)

    async def get_host_credential(self, host_id: int) -> HostCredential | None:
        async with self.pool.acquire() as c:
            row = await c.fetchrow("SELECT * FROM host_credentials WHERE host_id=$1", host_id)
        return _row_to_credential(row) if row else None

    async def delete_host_credential(self, host_id: int) -> bool:
        async with self.pool.acquire() as c:
            res = await c.execute("DELETE FROM host_credentials WHERE host_id=$1", host_id)
        return res.endswith(" 1")

    async def mark_credential_used(self, host_id: int, *, now: int | None = None) -> None:
        ts = int(now if now is not None else time.time())
        async with self.pool.acquire() as c:
            await c.execute(
                """
                UPDATE host_credentials
                SET last_used_at=$2, last_error=NULL, updated_at=$2
                WHERE host_id=$1
                """,
                host_id,
                ts,
            )

    async def mark_credential_error(
        self, host_id: int, error: str, *, now: int | None = None
    ) -> None:
        ts = int(now if now is not None else time.time())
        async with self.pool.acquire() as c:
            await c.execute(
                """
                UPDATE host_credentials
                SET last_error=$2, updated_at=$3
                WHERE host_id=$1
                """,
                host_id,
                redact_error(error),
                ts,
            )

    # ---------- samples ----------
    async def insert_sample(self, host_id: int, s: SampleIn) -> int:
        async with self.pool.acquire() as c:
            row = await c.fetchrow(
                """
                INSERT INTO samples(
                  host_id, ts, reachable, state, load_5m, nproc, load_ratio,
                  cpu_idle_pct, mem_used_pct, disk_root_pct, active_users, min_idle_sec,
                  top_user, top_user_from, raw_excerpt, error, reasons_json
                ) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16,$17::jsonb)
                RETURNING id
                """,
                host_id,
                s.ts,
                s.reachable,
                s.state,
                s.load_5m,
                s.nproc,
                s.load_ratio,
                s.cpu_idle_pct,
                s.mem_used_pct,
                s.disk_root_pct,
                s.active_users,
                s.min_idle_sec,
                s.top_user,
                s.top_user_from,
                s.raw_excerpt,
                s.error,
                json.dumps(s.reasons) if s.reasons else None,
            )
        return int(row["id"])

    async def latest_sample(self, host_id: int) -> SampleRow | None:
        async with self.pool.acquire() as c:
            row = await c.fetchrow(
                "SELECT * FROM samples WHERE host_id=$1 ORDER BY ts DESC LIMIT 1",
                host_id,
            )
        return _row_to_sample(row) if row else None

    # ---------- host_latest ----------
    async def upsert_host_latest(self, host_id: int, **fields: Any) -> None:
        # 接受 sqlite 同名 kwargs:ts/state/reachable/load_5m/.../top_user_from/commit
        # commit 仅 SqliteRepo 用,这里忽略。
        fields.pop("commit", None)
        async with self.pool.acquire() as c:
            await c.execute(
                """
                INSERT INTO host_latest(
                  host_id, ts, state, reachable, load_5m, nproc, load_ratio,
                  cpu_idle_pct, disk_root_pct, mem_used_pct, active_users, min_idle_sec,
                  top_user, top_user_from
                ) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14)
                ON CONFLICT(host_id) DO UPDATE SET
                  ts=EXCLUDED.ts, state=EXCLUDED.state, reachable=EXCLUDED.reachable,
                  load_5m=EXCLUDED.load_5m, nproc=EXCLUDED.nproc,
                  load_ratio=EXCLUDED.load_ratio, cpu_idle_pct=EXCLUDED.cpu_idle_pct,
                  disk_root_pct=EXCLUDED.disk_root_pct,
                  mem_used_pct=EXCLUDED.mem_used_pct, active_users=EXCLUDED.active_users,
                  min_idle_sec=EXCLUDED.min_idle_sec, top_user=EXCLUDED.top_user,
                  top_user_from=EXCLUDED.top_user_from
                """,
                host_id,
                fields["ts"],
                fields["state"],
                bool(fields["reachable"]),
                fields.get("load_5m"),
                fields.get("nproc"),
                fields.get("load_ratio"),
                fields.get("cpu_idle_pct"),
                fields.get("disk_root_pct"),
                fields.get("mem_used_pct"),
                fields.get("active_users"),
                fields.get("min_idle_sec"),
                fields.get("top_user"),
                fields.get("top_user_from"),
            )

    async def get_host_latest_map(self, host_ids: list[int]) -> dict[int, dict[str, Any]]:
        if not host_ids:
            return {}
        async with self.pool.acquire() as c:
            rows = await c.fetch(
                "SELECT * FROM host_latest WHERE host_id = ANY($1::bigint[])",
                host_ids,
            )
        return {r["host_id"]: dict(r) for r in rows}

    # ---------- state changes ----------
    async def record_state_change(
        self,
        host_id: int,
        ts: int,
        from_state: str | None,
        to_state: str,
        who: str | None = None,
    ) -> int:
        async with self.pool.acquire() as c:
            row = await c.fetchrow(
                "INSERT INTO state_changes(host_id, ts, from_state, to_state, who) "
                "VALUES($1,$2,$3,$4,$5) RETURNING id",
                host_id,
                ts,
                from_state,
                to_state,
                who,
            )
        return int(row["id"])

    # ---------- sessions ----------
    async def upsert_session(
        self,
        host_id: int,
        user: str,
        from_ip: str | None,
        tty: str | None,
        login_ts: int,
        logout_ts: int | None,
    ) -> None:
        async with self.pool.acquire() as c:
            await c.execute(
                """
                INSERT INTO sessions(host_id, "user", from_ip, tty, login_ts, logout_ts)
                VALUES($1,$2,$3,$4,$5,$6)
                ON CONFLICT(host_id, "user", tty, login_ts)
                DO UPDATE SET
                  logout_ts = COALESCE(EXCLUDED.logout_ts, sessions.logout_ts),
                  from_ip   = COALESCE(EXCLUDED.from_ip,   sessions.from_ip)
                """,
                host_id,
                user,
                from_ip,
                tty,
                login_ts,
                logout_ts,
            )

    async def latest_login_ts(self, host_id: int) -> int | None:
        async with self.pool.acquire() as c:
            row = await c.fetchrow(
                "SELECT MAX(login_ts) AS m FROM sessions WHERE host_id=$1", host_id
            )
        return row["m"] if row and row["m"] is not None else None

    async def mark_open_sessions_closed(self, host_id: int, ts: int) -> int:
        async with self.pool.acquire() as c:
            res = await c.execute(
                "UPDATE sessions SET logout_ts=$1 WHERE host_id=$2 AND logout_ts IS NULL "
                "AND login_ts <= $1",
                ts,
                host_id,
            )
        # "UPDATE 3" -> 3
        try:
            return int(res.split()[-1])
        except (IndexError, ValueError):
            return 0

    # ---------- boots ----------
    async def upsert_boot(self, host_id: int, boot_ts: int) -> None:
        async with self.pool.acquire() as c:
            await c.execute(
                "INSERT INTO boots(host_id, boot_ts) VALUES($1,$2) "
                "ON CONFLICT(host_id, boot_ts) DO NOTHING",
                host_id,
                boot_ts,
            )

    # ---------- settings ----------
    async def get_all_settings(self) -> dict[str, Any]:
        from backend.settings_defaults import DEFAULTS

        async with self.pool.acquire() as c:
            rows = await c.fetch("SELECT key, value FROM settings")
        stored: dict[str, Any] = {}
        for r in rows:
            v = r["value"]
            stored[r["key"]] = json.loads(v) if isinstance(v, str) else v
        out: dict[str, Any] = {}
        for k, default in DEFAULTS.items():
            out[k] = stored.get(k, default)
        return out

    async def update_settings(self, patch: dict[str, Any]) -> dict[str, Any]:
        from backend.settings_defaults import ALL_KEYS

        bad = set(patch) - ALL_KEYS
        if bad:
            raise ValueError(f"unknown settings keys: {sorted(bad)}")
        async with self.pool.acquire() as c, c.transaction():
            for k, v in patch.items():
                await c.execute(
                    "INSERT INTO settings(key, value) VALUES($1, $2::jsonb) "
                    "ON CONFLICT(key) DO UPDATE SET value=EXCLUDED.value",
                    k,
                    json.dumps(v),
                )
        return await self.get_all_settings()

    # ---------- prune ----------
    async def prune_old_data(self, **kw: Any) -> dict[str, int]:
        """PG 后端只清 raw_excerpt;samples/state_changes/sessions/boots
        的整行删除交给 TimescaleDB retention policy + (未来若需要) 显式
        DELETE。返回与 PruneResult 同形 dict 以便兼容上层日志输出。
        """
        from backend.settings_defaults import DEFAULTS

        now = int(kw.get("now") or time.time())
        raw_keep_h = int(kw.get("raw_excerpt_keep_hours") or DEFAULTS["raw_excerpt_keep_hours"])
        raw_cutoff = now - raw_keep_h * 3600
        async with self.pool.acquire() as c:
            res = await c.execute(
                "UPDATE samples SET raw_excerpt = NULL WHERE raw_excerpt IS NOT NULL AND ts < $1",
                raw_cutoff,
            )
        try:
            stripped = int(res.split()[-1])
        except (IndexError, ValueError):
            stripped = 0
        return {
            "deleted_samples": 0,
            "stripped_raw": stripped,
            "deleted_state_changes": 0,
            "deleted_sessions": 0,
            "deleted_boots": 0,
        }
