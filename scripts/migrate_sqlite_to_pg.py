#!/usr/bin/env python3
"""SQLite -> Postgres+TimescaleDB 一次性历史回填脚本。

幂等: 多次运行只补新数据 (按业务唯一键去重 / upsert)。

用法:
    python -m scripts.migrate_sqlite_to_pg \
        --src sqlite:///./dutpulse.db \
        --dst postgres://dutpulse:pass@127.0.0.1:5432/dutpulse \
        [--batch 5000] [--dry-run] [--reset-pg]

顺序:
    settings / hosts (保留原 id) / boots / sessions / state_changes /
    samples (按 ts asc 分批 COPY) / host_latest (照搬 SQLite 投影)

注:
* hosts.id 保留 SQLite 原值, INSERT 用 OVERRIDING SYSTEM VALUE 跳过 IDENTITY
  生成,跑完同步 sequence。
* samples 通过 asyncpg.copy_records_to_table 高速导入。
* 报告: 每张表的 src 行数 / dst 行数 / 写入耗时。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sqlite3
import sys
import time
from pathlib import Path

import asyncpg


def _open_sqlite(dsn: str) -> sqlite3.Connection:
    if not dsn.startswith("sqlite:///"):
        raise ValueError(f"src must be sqlite:///... got {dsn!r}")
    path = dsn[len("sqlite:///") :] or ":memory:"
    if path != ":memory:" and not Path(path).exists():
        raise FileNotFoundError(f"sqlite file not found: {path}")
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


def _count(conn: sqlite3.Connection, table: str) -> int:
    return int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])


async def _pg_count(pg: asyncpg.Connection, table: str) -> int:
    return int(await pg.fetchval(f"SELECT COUNT(*) FROM {table}"))


async def _migrate_settings(src: sqlite3.Connection, pg: asyncpg.Connection) -> int:
    rows = src.execute("SELECT key, value FROM settings").fetchall()
    n = 0
    for r in rows:
        # SQLite settings.value 是 JSON 字符串,直接塞进 PG JSONB。
        await pg.execute(
            "INSERT INTO settings(key, value) VALUES($1, $2::jsonb) "
            "ON CONFLICT(key) DO UPDATE SET value=EXCLUDED.value",
            r["key"],
            r["value"],
        )
        n += 1
    return n


async def _migrate_hosts(src: sqlite3.Connection, pg: asyncpg.Connection) -> int:
    rows = src.execute("SELECT * FROM hosts ORDER BY id").fetchall()
    if not rows:
        return 0
    async with pg.transaction():
        for r in rows:
            await pg.execute(
                """
                INSERT INTO hosts(
                  id, hostname, ssh_target, jump_target, category, group_name,
                  tags, enabled, notes, created_at, updated_at
                ) OVERRIDING SYSTEM VALUE
                VALUES($1,$2,$3,$4,$5,$6,$7::jsonb,$8,$9,$10,$11)
                ON CONFLICT(id) DO UPDATE SET
                  hostname=EXCLUDED.hostname, ssh_target=EXCLUDED.ssh_target,
                  jump_target=EXCLUDED.jump_target, category=EXCLUDED.category,
                  group_name=EXCLUDED.group_name, tags=EXCLUDED.tags,
                  enabled=EXCLUDED.enabled, notes=EXCLUDED.notes,
                  updated_at=EXCLUDED.updated_at
                """,
                r["id"],
                r["hostname"],
                r["ssh_target"],
                r["jump_target"],
                r["category"],
                r["group_name"],
                r["tags"] or "[]",
                bool(r["enabled"]),
                r["notes"],
                r["created_at"],
                r["updated_at"],
            )
        # 同步 IDENTITY sequence
        await pg.execute(
            "SELECT setval(pg_get_serial_sequence('hosts','id'), "
            "(SELECT COALESCE(MAX(id), 1) FROM hosts), true)"
        )
    return len(rows)


async def _migrate_boots(src: sqlite3.Connection, pg: asyncpg.Connection, batch: int) -> int:
    cur = src.execute("SELECT host_id, boot_ts FROM boots ORDER BY id")
    n = 0
    chunk: list[tuple] = []
    while True:
        rows = cur.fetchmany(batch)
        if not rows:
            break
        chunk.extend((r["host_id"], r["boot_ts"]) for r in rows)
        if len(chunk) >= batch:
            await pg.executemany(
                "INSERT INTO boots(host_id, boot_ts) VALUES($1,$2) "
                "ON CONFLICT(host_id, boot_ts) DO NOTHING",
                chunk,
            )
            n += len(chunk)
            chunk = []
    if chunk:
        await pg.executemany(
            "INSERT INTO boots(host_id, boot_ts) VALUES($1,$2) "
            "ON CONFLICT(host_id, boot_ts) DO NOTHING",
            chunk,
        )
        n += len(chunk)
    return n


async def _migrate_sessions(src: sqlite3.Connection, pg: asyncpg.Connection, batch: int) -> int:
    cur = src.execute(
        'SELECT host_id, "user", from_ip, tty, login_ts, logout_ts FROM sessions ORDER BY id'
    )
    n = 0
    while True:
        rows = cur.fetchmany(batch)
        if not rows:
            break
        await pg.executemany(
            """
            INSERT INTO sessions(host_id, "user", from_ip, tty, login_ts, logout_ts)
            VALUES($1,$2,$3,$4,$5,$6)
            ON CONFLICT(host_id, "user", tty, login_ts) DO UPDATE SET
              logout_ts = COALESCE(EXCLUDED.logout_ts, sessions.logout_ts),
              from_ip   = COALESCE(EXCLUDED.from_ip,   sessions.from_ip)
            """,
            [(r["host_id"], r["user"], r["from_ip"], r["tty"], r["login_ts"], r["logout_ts"]) for r in rows],
        )
        n += len(rows)
    return n


async def _migrate_state_changes(
    src: sqlite3.Connection, pg: asyncpg.Connection, batch: int
) -> int:
    """state_changes 没有业务唯一键,采用 (host_id, ts, to_state) 去重 trick:
    用临时表 + LEFT JOIN NOT EXISTS 跳过已有行;PG 端没有"
    在 source.id" 概念,所以仅按 (host_id, ts, to_state, from_state) 哈希去重。
    """
    # 简化:回填一次性 INSERT,假设回填只在初始化或全量重置时跑。
    # 幂等性靠"先按 (host_id, ts, from_state, to_state) 删除原行再插"达到。
    cur = src.execute(
        "SELECT host_id, ts, from_state, to_state, who FROM state_changes ORDER BY id"
    )
    n = 0
    while True:
        rows = cur.fetchmany(batch)
        if not rows:
            break
        # 逐行检查存在性: 大表上慢,但 state_changes 通常小 (每次状态切才记一行)。
        for r in rows:
            exists = await pg.fetchval(
                "SELECT 1 FROM state_changes WHERE host_id=$1 AND ts=$2 "
                "AND from_state IS NOT DISTINCT FROM $3 "
                "AND to_state=$4 AND who IS NOT DISTINCT FROM $5",
                r["host_id"],
                r["ts"],
                r["from_state"],
                r["to_state"],
                r["who"],
            )
            if exists:
                continue
            await pg.execute(
                "INSERT INTO state_changes(host_id, ts, from_state, to_state, who) "
                "VALUES($1,$2,$3,$4,$5)",
                r["host_id"],
                r["ts"],
                r["from_state"],
                r["to_state"],
                r["who"],
            )
            n += 1
    return n


async def _migrate_samples(src: sqlite3.Connection, pg: asyncpg.Connection, batch: int) -> int:
    """samples 用 asyncpg.copy_records_to_table 高速批量导入。
    幂等策略: 先看 PG 端 max(ts) per host_id,只导入新的。
    """
    # 初始为空时直接全量,否则按 (host_id, max_ts) 增量。
    pg_total = await _pg_count(pg, "samples")
    if pg_total == 0:
        where = ""
        params: tuple = ()
    else:
        # 取每个 host 的 max ts,做 IN/JOIN 不便;简化:取全局 max ts,只导入比它新的。
        # 这会丢失"过去某 host 后补的旧数据",但回填场景里不存在这种情况。
        max_ts = await pg.fetchval("SELECT COALESCE(MAX(ts), 0) FROM samples")
        where = " WHERE ts > ?"
        params = (int(max_ts),)

    sql = (
        "SELECT host_id, ts, reachable, load_5m, nproc, load_ratio, cpu_idle_pct, "
        "mem_used_pct, disk_root_pct, active_users, min_idle_sec, top_user, top_user_from, "
        "raw_excerpt, state, error, reasons_json FROM samples"
        f"{where} ORDER BY ts ASC"
    )
    cur = src.execute(sql, params)

    cols = [
        "host_id", "ts", "reachable", "load_5m", "nproc", "load_ratio",
        "cpu_idle_pct", "mem_used_pct", "disk_root_pct", "active_users",
        "min_idle_sec", "top_user", "top_user_from", "raw_excerpt",
        "state", "error", "reasons_json",
    ]
    n = 0
    while True:
        rows = cur.fetchmany(batch)
        if not rows:
            break
        # 转换: reachable INT->bool, reasons_json TEXT(JSON)->dict/list (PG JSONB)
        records: list[tuple] = []
        for r in rows:
            reasons = r["reasons_json"]
            if reasons is not None and isinstance(reasons, str):
                # asyncpg JSONB column 接受 str(已编码 JSON);保留原字符串。
                pass
            records.append(
                (
                    r["host_id"],
                    r["ts"],
                    bool(r["reachable"]),
                    r["load_5m"],
                    r["nproc"],
                    r["load_ratio"],
                    r["cpu_idle_pct"],
                    r["mem_used_pct"],
                    r["disk_root_pct"],
                    r["active_users"],
                    r["min_idle_sec"],
                    r["top_user"],
                    r["top_user_from"],
                    r["raw_excerpt"],
                    r["state"],
                    r["error"],
                    reasons,
                )
            )
        await pg.copy_records_to_table("samples", records=records, columns=cols)
        n += len(records)
    return n


async def _migrate_host_latest(src: sqlite3.Connection, pg: asyncpg.Connection) -> int:
    rows = src.execute("SELECT * FROM host_latest").fetchall()
    if not rows:
        return 0
    async with pg.transaction():
        for r in rows:
            await pg.execute(
                """
                INSERT INTO host_latest(
                  host_id, ts, state, reachable, load_5m, nproc, load_ratio,
                  disk_root_pct, mem_used_pct, active_users, min_idle_sec,
                  top_user, top_user_from
                ) VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13)
                ON CONFLICT(host_id) DO UPDATE SET
                  ts=EXCLUDED.ts, state=EXCLUDED.state, reachable=EXCLUDED.reachable,
                  load_5m=EXCLUDED.load_5m, nproc=EXCLUDED.nproc,
                  load_ratio=EXCLUDED.load_ratio, disk_root_pct=EXCLUDED.disk_root_pct,
                  mem_used_pct=EXCLUDED.mem_used_pct, active_users=EXCLUDED.active_users,
                  min_idle_sec=EXCLUDED.min_idle_sec, top_user=EXCLUDED.top_user,
                  top_user_from=EXCLUDED.top_user_from
                """,
                r["host_id"], r["ts"], r["state"], bool(r["reachable"]),
                r["load_5m"], r["nproc"], r["load_ratio"], r["disk_root_pct"],
                r["mem_used_pct"], r["active_users"], r["min_idle_sec"],
                r["top_user"], r["top_user_from"],
            )
    return len(rows)


async def _reset_pg(pg: asyncpg.Connection) -> None:
    """--reset-pg: 把所有业务表清空,IDENTITY 重置。慎用。"""
    await pg.execute(
        "TRUNCATE hosts, samples, host_latest, state_changes, sessions, boots, "
        "heatmap_buckets, settings RESTART IDENTITY CASCADE"
    )


async def _verify(src: sqlite3.Connection, pg: asyncpg.Connection) -> tuple[bool, list[str]]:
    """对比关键表行数,允许 PG >= SQLite (PG 已清 raw_excerpt 等不影响 count)。"""
    notes: list[str] = []
    ok = True
    for table in ("hosts", "samples", "host_latest", "state_changes", "sessions", "boots", "settings"):
        s = _count(src, table)
        p = await _pg_count(pg, table)
        line = f"  {table:14s} src={s:>8d} dst={p:>8d}"
        if p < s:
            ok = False
            line += "  [MISSING in PG]"
        elif p > s:
            line += "  (extra in PG, ok)"
        notes.append(line)
    return ok, notes


async def main_async(args: argparse.Namespace) -> int:
    src = _open_sqlite(args.src)
    pg = await asyncpg.connect(args.dst)
    try:
        if args.reset_pg:
            print("[!] --reset-pg: TRUNCATE all tables")
            if not args.dry_run:
                await _reset_pg(pg)

        report: list[tuple[str, int, float]] = []

        for name, fn, takes_batch in (
            ("settings", _migrate_settings, False),
            ("hosts", _migrate_hosts, False),
            ("boots", _migrate_boots, True),
            ("sessions", _migrate_sessions, True),
            ("state_changes", _migrate_state_changes, True),
            ("samples", _migrate_samples, True),
            ("host_latest", _migrate_host_latest, False),
        ):
            t0 = time.time()
            if args.dry_run:
                n = _count(src, name) if name != "settings" else _count(src, "settings")
                report.append((name, n, 0.0))
                print(f"[dry-run] {name}: would write ~{n} rows")
                continue
            kwargs = {"batch": args.batch} if takes_batch else {}
            n = await fn(src, pg, **kwargs)
            dt = time.time() - t0
            report.append((name, n, dt))
            print(f"[{name}] wrote {n} rows in {dt:.2f}s")

        print("---- counts ----")
        ok, notes = await _verify(src, pg)
        for line in notes:
            print(line)
        print(f"verify: {'OK' if ok else 'FAIL'}")
        return 0 if ok or args.dry_run else 2
    finally:
        await pg.close()
        src.close()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True, help="sqlite:///path/to/db.sqlite")
    ap.add_argument("--dst", required=True, help="postgres://user:pass@host:port/db")
    ap.add_argument("--batch", type=int, default=5000)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--reset-pg", action="store_true", help="TRUNCATE PG tables before migrating")
    args = ap.parse_args()
    return asyncio.run(main_async(args))


if __name__ == "__main__":
    sys.exit(main())
