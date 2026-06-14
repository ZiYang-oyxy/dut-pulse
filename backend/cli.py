"""DUT Pulse — operational CLI (PG-only)。

Usage:
  python -m backend.cli init-db   [--dsn DSN]
  python -m backend.cli show-config [--dsn DSN]
  python -m backend.cli set-config KEY=VALUE [...] [--dsn DSN]
  python -m backend.cli add-host SSH_TARGET [--hostname N] [--category C]
                                 [--group G] [--tag X] [--dsn DSN]
  python -m backend.cli edit-host LOCATOR [--category C] [--group G]
                                  [--set-tags a,b,c] [--add-tag X]
                                  [--remove-tag Y] [--dsn DSN]
  python -m backend.cli list-hosts [--dsn DSN]
  python -m backend.cli set-credential HOST --user USER --password-stdin [--dsn DSN]
  python -m backend.cli show-credential HOST [--dsn DSN]
  python -m backend.cli delete-credential HOST [--dsn DSN]
  python -m backend.cli dashboard [--dsn DSN] [--category C] [--group G] [--tag X]
                                  [--state S] [-q TEXT] [--sort KEY]
                                  [--no-color] [--no-heat] [--json]
  python -m backend.cli prune    [--dsn DSN] [--now TS]
  python -m backend.cli sample-now HOST [--dsn DSN]

DSN 默认读 $DUT_PULSE_DSN;未设置时报错退出。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from typing import Any

from backend.credentials import CredentialKeyMissing, encrypt_secret, load_secret_key
from backend.models import HostCredential, HostCredentialPublic, HostIn, HostOut, HostPatch
from backend.repo import Repo, make_repo
from backend.repo.repo import PgRepo

# Sentinel to distinguish "flag not passed" from "flag passed with empty string".
_UNSET: Any = object()


def _dsn(args: argparse.Namespace) -> str:
    dsn = args.dsn or os.environ.get("DUT_PULSE_DSN", "")
    if not dsn:
        print(
            "[FAIL] DUT_PULSE_DSN not set; pass --dsn or export DUT_PULSE_DSN=postgres://...",
            file=sys.stderr,
        )
        raise SystemExit(2)
    return dsn


async def _with_repo(dsn: str, fn):
    """Open a repo, run async fn(repo), close. Returns fn's return value."""
    repo = make_repo(dsn)
    await repo.init()
    try:
        return await fn(repo)
    finally:
        await repo.close()


def _run(dsn: str, fn) -> Any:
    return asyncio.run(_with_repo(dsn, fn))


def _coerce(v: str) -> Any:
    """Best-effort JSON parse of a CLI value."""
    if v.lower() == "null":
        return None
    try:
        return json.loads(v)
    except json.JSONDecodeError:
        return v


def cmd_init_db(args: argparse.Namespace) -> int:
    dsn = _dsn(args)
    # PgRepo.init() applies schema (idempotent).
    _run(dsn, lambda repo: _noop(repo))
    print(json.dumps({"dsn": dsn, "ok": True}))
    return 0


async def _noop(repo: Repo) -> None:  # noqa: ARG001
    return None


def cmd_show_config(args: argparse.Namespace) -> int:
    out = _run(_dsn(args), lambda repo: repo.get_all_settings())
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0


def cmd_set_config(args: argparse.Namespace) -> int:
    patch: dict[str, Any] = {}
    for kv in args.kv:
        if "=" not in kv:
            print(f"bad arg: {kv}", file=sys.stderr)
            return 2
        k, v = kv.split("=", 1)
        patch[k] = _coerce(v)
    out = _run(_dsn(args), lambda repo: repo.update_settings(patch))
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0


def cmd_add_host(args: argparse.Namespace) -> int:
    host_in = HostIn(
        hostname=args.hostname or args.ssh_target,
        ssh_target=args.ssh_target,
        jump_target=args.jump,
        category=args.category,
        group_name=args.group,
        tags=args.tag or [],
    )
    h = _run(_dsn(args), lambda repo: repo.add_host(host_in))
    print(json.dumps(h.model_dump(), indent=2, ensure_ascii=False))
    return 0


def cmd_edit_host(args: argparse.Namespace) -> int:
    if args.set_tags is not None and (args.add_tag or args.remove_tag):
        print(
            "error: --set-tags is mutually exclusive with --add-tag/--remove-tag",
            file=sys.stderr,
        )
        return 2

    has_category = args.category is not _UNSET
    has_group = args.group is not _UNSET
    has_set_tags = args.set_tags is not None
    has_tag_mut = bool(args.add_tag or args.remove_tag)
    if not (has_category or has_group or has_set_tags or has_tag_mut):
        print(
            "error: at least one of --category/--group/--set-tags/--add-tag/--remove-tag required",
            file=sys.stderr,
        )
        return 2

    async def _do(repo: Repo) -> dict[str, Any] | None:
        if args.locator.isdigit():
            host = await repo.get_host(int(args.locator))
        else:
            host = await repo.get_host_by_target(args.locator)
        if host is None:
            return None

        patch_fields: dict[str, Any] = {}
        if has_category:
            patch_fields["category"] = args.category or None
        if has_group:
            patch_fields["group_name"] = args.group or None
        if has_set_tags:
            patch_fields["tags"] = (
                [] if args.set_tags == "" else [t for t in args.set_tags.split(",") if t]
            )
        elif has_tag_mut:
            new_tags = list(host.tags)
            for t in args.add_tag:
                if t not in new_tags:
                    new_tags.append(t)
            for t in args.remove_tag:
                if t in new_tags:
                    new_tags.remove(t)
            patch_fields["tags"] = new_tags

        after = await repo.update_host(host.id, HostPatch(**patch_fields))
        return after.model_dump() if after else None

    out = _run(_dsn(args), _do)
    if out is None:
        print(json.dumps({"error": "host not found", "locator": args.locator}), file=sys.stderr)
        return 2
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0


def cmd_list_hosts(args: argparse.Namespace) -> int:
    hosts = _run(_dsn(args), lambda repo: repo.list_hosts())
    print(json.dumps([h.model_dump() for h in hosts], indent=2, ensure_ascii=False))
    return 0


async def _locate_host(repo: Repo, locator: str) -> HostOut | None:
    if locator.isdigit():
        return await repo.get_host(int(locator))
    return await repo.get_host_by_target(locator)


def _credential_public(credential: HostCredential) -> dict[str, Any]:
    return HostCredentialPublic(**credential.model_dump(exclude={"secret_enc"})).model_dump()


def cmd_set_credential(args: argparse.Namespace) -> int:
    if not args.password_stdin:
        print("error: --password-stdin is required", file=sys.stderr)
        return 2

    password = sys.stdin.read().strip()
    if not password:
        print("error: password from stdin is empty", file=sys.stderr)
        return 2

    try:
        secret_enc = encrypt_secret(password, load_secret_key())
    except CredentialKeyMissing as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2

    async def _do(repo: Repo) -> dict[str, Any] | None:
        host = await _locate_host(repo, args.host)
        if host is None:
            return None
        credential = await repo.upsert_host_credential(
            host.id,
            auth_type="password",
            username=args.user,
            secret_enc=secret_enc,
        )
        return _credential_public(credential)

    out = _run(_dsn(args), _do)
    if out is None:
        print(json.dumps({"error": "host not found", "locator": args.host}), file=sys.stderr)
        return 2
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0


def cmd_show_credential(args: argparse.Namespace) -> int:
    async def _do(repo: Repo) -> dict[str, Any] | None:
        host = await _locate_host(repo, args.host)
        if host is None:
            return None
        credential = await repo.get_host_credential(host.id)
        return _credential_public(credential) if credential is not None else None

    out = _run(_dsn(args), _do)
    if out is None:
        print(json.dumps({"error": "credential not found", "locator": args.host}), file=sys.stderr)
        return 2
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0


def cmd_delete_credential(args: argparse.Namespace) -> int:
    async def _do(repo: Repo) -> dict[str, Any] | None:
        host = await _locate_host(repo, args.host)
        if host is None:
            return None
        deleted = await repo.delete_host_credential(host.id)
        return {"host_id": host.id, "deleted": deleted}

    out = _run(_dsn(args), _do)
    if out is None:
        print(json.dumps({"error": "host not found", "locator": args.host}), file=sys.stderr)
        return 2
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0


# ------------------------------------------------------------------ ls --

# 状态 → (中文名, ANSI 前景色)。与 frontend/src/lib/states.ts STATE_INFO 对齐。
_STATE_LABEL: dict[str, str] = {
    "BUSY": "占用",
    "OCCUPIED": "在用",
    "IDLE_R": "空跑",
    "FREE": "空闲",
    "UNREACH": "失联",
    "AUTHFAIL": "拒登",
}


def _fg(r: int, g: int, b: int) -> str:
    return f"\x1b[38;2;{r};{g};{b}m"


_STATE_ANSI: dict[str, str] = {
    "BUSY": _fg(0xFF, 0x55, 0x77),
    "OCCUPIED": _fg(0xFF, 0xB3, 0x47),
    "IDLE_R": _fg(0x58, 0xD6, 0xFF),
    "FREE": _fg(0x00, 0xE0, 0xA4),
    "UNREACH": _fg(0x51, 0x61, 0x6A),
    "AUTHFAIL": _fg(0xA7, 0x8B, 0xFA),
}
_STALE_ANSI = _fg(0x6F, 0x80, 0x87)
_ANSI_RESET = "\x1b[0m"
_ANSI_DIM = "\x1b[2m"
_ANSI_BOLD = "\x1b[1m"
_ANSI_ITALIC = "\x1b[3m"

_THR = {
    "cpu": (70, 90),
    "mem": (80, 92),
    "disk": (80, 90),
}


def _level_ansi(pct: float | None, kind: str) -> tuple[str, bool]:
    if pct is None:
        return ("", False)
    warn, danger = _THR[kind]
    if pct >= danger:
        return (_STATE_ANSI["BUSY"], True)
    if pct >= warn:
        return (_STATE_ANSI["OCCUPIED"], False)
    return ("", False)


def _cpu_busy_pct(cpu_idle_pct: Any, load_5m: Any, nproc: Any) -> Any:
    if cpu_idle_pct is not None:
        return round(max(0.0, min(100.0, 100.0 - float(cpu_idle_pct))), 1)
    if load_5m is None or nproc is None or not nproc:
        return None
    return round(min(100.0, (load_5m / nproc) * 100.0), 1)


def _state_block_rgb(s: str) -> tuple[int, int, int] | None:
    rgb_map = {
        "BUSY": (0xFF, 0x55, 0x77),
        "OCCUPIED": (0xFF, 0xB3, 0x47),
        "IDLE_R": (0x58, 0xD6, 0xFF),
        "FREE": (0x00, 0xE0, 0xA4),
        "UNREACH": (0x51, 0x61, 0x6A),
        "AUTHFAIL": (0xA7, 0x8B, 0xFA),
    }
    return rgb_map.get(s)


_BLOCK = "█"
_BLOCK_EMPTY = "·"


def _render_state_heatbar(buckets: list[str]) -> str:
    out: list[str] = []
    for b in buckets:
        rgb = _state_block_rgb(b)
        if rgb is None:
            out.append(f"{_ANSI_DIM}{_BLOCK_EMPTY}{_ANSI_RESET}")
        else:
            out.append(f"{_fg(*rgb)}{_BLOCK}{_ANSI_RESET}")
    return "".join(out)


def _fmt_duration(sec: int | None) -> str:
    if sec is None:
        return "—"
    s = max(0, int(sec))
    if s < 60:
        return f"{s}s"
    m = s // 60
    if m < 60:
        return f"{m}m"
    h = m // 60
    if h < 24:
        rm = m % 60
        return f"{h}h {rm}m" if rm else f"{h}h"
    d = h // 24
    rh = h % 24
    return f"{d}d {rh}h" if rh else f"{d}d"


def _fmt_pct(p: float | None) -> str:
    if p is None:
        return "—"
    return f"{round(p)}%"


def _fmt_user_cell(c: dict[str, Any]) -> str:
    top_user = c.get("top_user")
    if not top_user:
        return "—"
    src = c.get("top_user_from")
    out = f"{top_user}@{src}" if src else top_user
    n = c.get("active_users")
    if n is not None and n >= 2:
        out += f" ×{n}"
    return out


def _ip_of(ssh_target: str) -> str:
    return ssh_target.split("@", 1)[1] if "@" in ssh_target else ssh_target


_TAG_DISPLAY_LIMIT = 3


def _fmt_tags(tags: list[str] | None) -> str:
    if not tags:
        return "—"
    head = tags[:_TAG_DISPLAY_LIMIT]
    rendered = " ".join(f"#{t}" for t in head)
    overflow = len(tags) - len(head)
    if overflow > 0:
        rendered += f" +{overflow}"
    return rendered


_STATE_PRIORITY: dict[str, int] = {
    "BUSY": 0,
    "IDLE_R": 1,
    "OCCUPIED": 2,
    "FREE": 3,
    "AUTHFAIL": 4,
    "UNREACH": 5,
}


def _sort_key(item: dict[str, Any], key: str) -> tuple[int, Any]:
    cur = item["current"]
    if key == "hostname":
        return (0, item["hostname"])
    if key == "state":
        return (0, _STATE_PRIORITY.get(item["state"], 99))
    if key == "min_idle_sec":
        v = cur.get("min_idle_sec")
    else:
        return (0, 0)
    return (1, 0) if v is None else (0, v)


_SORT_KEYS = (
    "hostname",
    "state",
    "min_idle_sec",
)


def _visible_len(s: str) -> int:
    import re
    import unicodedata

    plain = re.sub(r"\x1b\[[0-9;]*m", "", s)
    w = 0
    for ch in plain:
        w += 2 if unicodedata.east_asian_width(ch) in ("F", "W") else 1
    return w


def _pad(s: str, width: int, *, right: bool = False) -> str:
    deficit = width - _visible_len(s)
    if deficit <= 0:
        return s
    return (" " * deficit) + s if right else s + (" " * deficit)


async def _fetch_dashboard_items(
    repo: PgRepo,
    *,
    category: str | None,
    group: str | None,
    tag: str | None,
    state: str | None,
    q: str | None,
) -> list[dict[str, Any]]:
    """从 PG 拉 hosts + host_latest + sessions 最近登录 + 24h heatmap。"""
    where: list[str] = ["h.enabled = TRUE"]
    args: list[Any] = []
    i = 1
    if state:
        where.append(f"hl.state = ${i}")
        args.append(state)
        i += 1
    if category:
        where.append(f"h.category = ${i}")
        args.append(category)
        i += 1
    if group:
        where.append(f"h.group_name = ${i}")
        args.append(group)
        i += 1
    if tag:
        where.append(f"h.tags @> ${i}::jsonb")
        args.append(json.dumps([tag]))
        i += 1
    if q:
        where.append(f"(h.hostname ILIKE ${i} OR h.ssh_target ILIKE ${i + 1})")
        args.extend([f"%{q}%", f"%{q}%"])
        i += 2
    where_sql = " WHERE " + " AND ".join(where)

    now = int(time.time())
    buckets, bucket_sec = 24, 3600
    win_start = now - buckets * bucket_sec

    async with repo.pool.acquire() as c:
        host_rows = await c.fetch(
            f"""
            SELECT h.*, hl.ts AS latest_ts, hl.state AS latest_state,
                   hl.load_5m AS latest_load_5m, hl.nproc AS latest_nproc,
                   hl.load_ratio AS latest_load_ratio,
                   hl.cpu_idle_pct AS latest_cpu_idle_pct,
                   hl.disk_root_pct AS latest_disk_root_pct,
                   hl.mem_used_pct AS latest_mem_used_pct,
                   hl.active_users AS latest_active_users,
                   hl.min_idle_sec AS latest_min_idle_sec,
                   hl.top_user AS latest_top_user,
                   hl.top_user_from AS latest_top_user_from
            FROM hosts h LEFT JOIN host_latest hl ON hl.host_id = h.id
            {where_sql}
            ORDER BY h.hostname
            """,
            *args,
        )
        host_ids = [r["id"] for r in host_rows]

        last_login: dict[int, int] = {}
        heatmap: dict[int, list[str]] = {}
        if host_ids:
            ll_rows = await c.fetch(
                "SELECT host_id, MAX(login_ts) AS ll FROM sessions "
                "WHERE host_id = ANY($1::bigint[]) GROUP BY host_id",
                host_ids,
            )
            last_login = {r["host_id"]: r["ll"] for r in ll_rows if r["ll"] is not None}

            PRIORITY = ["BUSY", "IDLE_R", "OCCUPIED", "FREE", "UNREACH"]
            prio_case = (
                "CASE state "
                + " ".join(f"WHEN '{s}' THEN {idx}" for idx, s in enumerate(PRIORITY))
                + f" ELSE {len(PRIORITY)} END"
            )
            hm_sql = f"""
                WITH agg AS (
                  SELECT host_id, (($1 - ts)/$2)::int AS bucket_idx, state,
                         {prio_case} AS prio
                  FROM samples
                  WHERE host_id = ANY($3::bigint[]) AND ts >= $4 AND ts < $5
                  GROUP BY host_id, bucket_idx, state
                ),
                ranked AS (
                  SELECT host_id, bucket_idx, state,
                         ROW_NUMBER() OVER (PARTITION BY host_id, bucket_idx ORDER BY prio ASC) AS rn
                  FROM agg
                )
                SELECT host_id, bucket_idx, state FROM ranked WHERE rn = 1
            """
            hm_rows = await c.fetch(hm_sql, now, bucket_sec, host_ids, win_start, now)
            best: dict[tuple[int, int], str] = {
                (r["host_id"], r["bucket_idx"]): r["state"] for r in hm_rows
            }
            for hid in host_ids:
                arr = ["NONE"] * buckets
                for k in range(buckets):
                    v = best.get((hid, k))
                    if v is not None:
                        arr[k] = v
                arr.reverse()
                heatmap[hid] = arr

        stale_days_v = await c.fetchval("SELECT value FROM settings WHERE key='stale_days'")

    from backend.settings_defaults import DEFAULTS

    if stale_days_v is None:
        stale_days = int(DEFAULTS["stale_days"])
    else:
        stale_days = int(
            json.loads(stale_days_v) if isinstance(stale_days_v, str) else stale_days_v
        )
    stale_threshold = stale_days * 86400

    items: list[dict[str, Any]] = []
    for r in host_rows:
        d = dict(r)
        tags_raw = d.get("tags")
        if isinstance(tags_raw, str):
            try:
                tags_v = json.loads(tags_raw)
            except (TypeError, ValueError):
                tags_v = []
        else:
            tags_v = tags_raw or []
        hid = d["id"]
        ll = last_login.get(hid)
        stale = (ll is None) or ((now - ll) > stale_threshold)
        cur_state = d.get("latest_state") or "UNREACH"
        items.append(
            {
                "id": hid,
                "hostname": d["hostname"],
                "ssh_target": d["ssh_target"],
                "category": d.get("category"),
                "group": d.get("group_name"),
                "tags": tags_v,
                "state": cur_state,
                "stale": stale,
                "current": {
                    "load_ratio": d.get("latest_load_ratio"),
                    "load_5m": d.get("latest_load_5m"),
                    "nproc": d.get("latest_nproc"),
                    "active_users": d.get("latest_active_users"),
                    "min_idle_sec": d.get("latest_min_idle_sec"),
                    "top_user": d.get("latest_top_user"),
                    "top_user_from": d.get("latest_top_user_from"),
                    "disk_root_pct": d.get("latest_disk_root_pct"),
                    "mem_used_pct": d.get("latest_mem_used_pct"),
                    "cpu_busy_pct": _cpu_busy_pct(
                        d.get("latest_cpu_idle_pct"),
                        d.get("latest_load_5m"),
                        d.get("latest_nproc"),
                    ),
                    "last_login_ts": ll,
                },
                "heatmap": heatmap.get(hid, ["NONE"] * 24),
            }
        )
    return items


def _render_table(items: list[dict[str, Any]], *, color: bool, heat: bool = True) -> str:
    show_heat = color and heat and any(it.get("heatmap") for it in items)
    headers = [
        "主机",
        "IP",
        "状态",
        "离开时长",
        "活跃来源",
        "类型",
        "分组",
        "标签",
        "CPU",
        "内存",
        "磁盘",
    ]
    right_align = {3, 8, 9, 10}
    if show_heat:
        headers.append("活跃热力(24h)")

    rows: list[list[str]] = []
    for it in items:
        cur = it["current"]
        state = it["state"]
        stale = bool(it.get("stale")) and state != "UNREACH"
        faded = state == "UNREACH" or stale

        label = _STATE_LABEL.get(state, state)
        host = it["hostname"]
        ip = _ip_of(it["ssh_target"])
        idle = _fmt_duration(cur.get("min_idle_sec"))
        user = _fmt_user_cell(cur)
        cpu_pct = cur.get("cpu_busy_pct")
        mem_pct = cur.get("mem_used_pct")
        disk_pct = cur.get("disk_root_pct")
        cpu = _fmt_pct(cpu_pct)
        mem = _fmt_pct(mem_pct)
        disk = _fmt_pct(disk_pct)
        category_cell = it.get("category") or "—"
        group_cell = it.get("group") or "—"
        tags_cell = _fmt_tags(it.get("tags") or [])

        if color:
            state_ansi = _STATE_ANSI.get(state, "")
            if stale:
                state_cell = (
                    f"{state_ansi}{_ANSI_BOLD}{label}{_ANSI_RESET}"
                    f"{_STALE_ANSI}{_ANSI_ITALIC}·沉寂{_ANSI_RESET}"
                )
            else:
                state_cell = f"{state_ansi}{_ANSI_BOLD}{label}{_ANSI_RESET}"
            if faded:
                host_cell = f"{_ANSI_DIM}{host}{_ANSI_RESET}"
                ip = f"{_ANSI_DIM}{ip}{_ANSI_RESET}"
                idle = f"{_ANSI_DIM}{idle}{_ANSI_RESET}"
                user = f"{_ANSI_DIM}{user}{_ANSI_RESET}"
                cpu = f"{_ANSI_DIM}{cpu}{_ANSI_RESET}"
                mem = f"{_ANSI_DIM}{mem}{_ANSI_RESET}"
                disk = f"{_ANSI_DIM}{disk}{_ANSI_RESET}"
            else:
                host_cell = host
                for label_cell, raw, kind, formatted in (
                    ("cpu", cpu_pct, "cpu", cpu),
                    ("mem", mem_pct, "mem", mem),
                    ("disk", disk_pct, "disk", disk),
                ):
                    ansi, bold = _level_ansi(raw, kind)
                    if ansi:
                        styled = f"{ansi}{_ANSI_BOLD if bold else ''}{formatted}{_ANSI_RESET}"
                        if label_cell == "cpu":
                            cpu = styled
                        elif label_cell == "mem":
                            mem = styled
                        else:
                            disk = styled
        else:
            host_cell = host
            state_cell = label + ("·沉寂" if stale else "")

        cells = [
            host_cell,
            ip,
            state_cell,
            idle,
            user,
            category_cell,
            group_cell,
            tags_cell,
            cpu,
            mem,
            disk,
        ]
        if show_heat:
            heat_state = _render_state_heatbar(it.get("heatmap") or [])
            if faded and heat_state:
                heat_state = f"{_ANSI_DIM}{heat_state}{_ANSI_RESET}"
            cells.append(heat_state)
        rows.append(cells)

    widths = [_visible_len(h) for h in headers]
    for r in rows:
        for i, c in enumerate(r):
            widths[i] = max(widths[i], _visible_len(c))

    out: list[str] = []
    out.append("  ".join(_pad(h, widths[i]) for i, h in enumerate(headers)))
    out.append("  ".join("-" * widths[i] for i in range(len(headers))))
    if not rows:
        out.append("(no hosts)")
    else:
        for r in rows:
            out.append(
                "  ".join(_pad(c, widths[i], right=(i in right_align)) for i, c in enumerate(r))
            )
    return "\n".join(out)


def cmd_dashboard(args: argparse.Namespace) -> int:
    dsn = _dsn(args)

    async def _do(repo: Repo) -> list[dict[str, Any]]:
        if not isinstance(repo, PgRepo):
            raise RuntimeError("dashboard requires PgRepo backend")
        return await _fetch_dashboard_items(
            repo,
            category=args.category,
            group=args.group,
            tag=args.tag,
            state=args.state,
            q=args.q,
        )

    items = _run(dsn, _do)

    if args.sort:
        items.sort(key=lambda it: _sort_key(it, args.sort))
    else:
        items.sort(
            key=lambda it: (
                1 if (it["state"] == "UNREACH" or it.get("stale")) else 0,
                _STATE_PRIORITY.get(it["state"], 99),
                it["hostname"],
            )
        )

    if args.json:
        for it in items:
            it.pop("heatmap", None)
        print(json.dumps({"hosts": items}, indent=2, ensure_ascii=False))
        return 0

    color = (not args.no_color) and sys.stdout.isatty()
    print(_render_table(items, color=color, heat=not args.no_heat))
    return 0


def cmd_prune(args: argparse.Namespace) -> int:
    now = int(args.now) if args.now is not None else int(time.time())

    async def _do(repo: Repo) -> dict[str, Any]:
        cfg = await repo.get_all_settings()
        return await repo.prune_old_data(
            retention_days=cfg["retention_days"],
            raw_excerpt_keep_hours=cfg["raw_excerpt_keep_hours"],
            now=now,
        )

    res = _run(_dsn(args), _do)
    out = (
        res
        if isinstance(res, dict)
        else {
            "deleted_samples": getattr(res, "deleted_samples", 0),
            "stripped_raw": getattr(res, "stripped_raw", 0),
            "deleted_state_changes": getattr(res, "deleted_state_changes", 0),
            "deleted_sessions": getattr(res, "deleted_sessions", 0),
        }
    )
    print(json.dumps(out, indent=2))
    return 0


def cmd_sample_now(args: argparse.Namespace) -> int:
    from backend.collector import sample_one
    from backend.ssh_runner import AsyncSshExecutor

    async def _do(repo: Repo) -> dict[str, Any]:
        if args.host.isdigit():
            host = await repo.get_host(int(args.host))
        else:
            host = await repo.get_host_by_target(args.host)
        if host is None:
            return {"error": "host not found", "input": args.host}
        cfg = await repo.get_all_settings()
        executor = AsyncSshExecutor()
        try:
            res = await sample_one(host, executor, repo, cfg)
        finally:
            close = getattr(executor, "close", None)
            if close is not None:
                await close()
        return {
            "host_id": res.host_id,
            "state": res.state,
            "stale": res.stale,
            "sample_id": res.sample_id,
            "error": res.error,
            "reasons": res.reasons,
        }

    out = _run(_dsn(args), _do)
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0 if "error" not in out else 2


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--dsn",
        help="PostgreSQL DSN (default: $DUT_PULSE_DSN)",
    )

    p = argparse.ArgumentParser(prog="dut-pulse-cli", parents=[common])
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init-db", parents=[common]).set_defaults(func=cmd_init_db)
    sub.add_parser("show-config", parents=[common]).set_defaults(func=cmd_show_config)

    sp = sub.add_parser("set-config", parents=[common])
    sp.add_argument("kv", nargs="+", help="KEY=VALUE pairs (VALUE is JSON)")
    sp.set_defaults(func=cmd_set_config)

    sp = sub.add_parser("add-host", parents=[common])
    sp.add_argument("ssh_target")
    sp.add_argument("--hostname")
    sp.add_argument("--category")
    sp.add_argument("--group")
    sp.add_argument("--tag", action="append")
    sp.add_argument("--jump", help="optional jump host, e.g. jump@192.0.2.1")
    sp.set_defaults(func=cmd_add_host)

    sp = sub.add_parser("edit-host", parents=[common], help="edit a host's category/group/tags")
    sp.add_argument("locator", help="host id (number) or ssh_target")
    sp.add_argument("--category", default=_UNSET, help="set category; '' to clear")
    sp.add_argument("--group", default=_UNSET, help="set group; '' to clear")
    sp.add_argument(
        "--set-tags",
        default=None,
        help="comma-separated tag list (replaces); '' clears all tags",
    )
    sp.add_argument("--add-tag", action="append", default=[])
    sp.add_argument("--remove-tag", action="append", default=[])
    sp.set_defaults(func=cmd_edit_host)

    sub.add_parser("list-hosts", parents=[common]).set_defaults(func=cmd_list_hosts)

    sp = sub.add_parser(
        "set-credential",
        parents=[common],
        help="set encrypted SSH password fallback credential for a host",
    )
    sp.add_argument("host", help="host id (number) or ssh_target")
    sp.add_argument("--user", required=True)
    sp.add_argument("--password-stdin", action="store_true", help="read password from stdin")
    sp.set_defaults(func=cmd_set_credential)

    sp = sub.add_parser(
        "show-credential",
        parents=[common],
        help="show safe SSH credential metadata for a host",
    )
    sp.add_argument("host", help="host id (number) or ssh_target")
    sp.set_defaults(func=cmd_show_credential)

    sp = sub.add_parser(
        "delete-credential",
        parents=[common],
        help="delete SSH password fallback credential for a host",
    )
    sp.add_argument("host", help="host id (number) or ssh_target")
    sp.set_defaults(func=cmd_delete_credential)

    sp = sub.add_parser(
        "dashboard",
        parents=[common],
        help="print host dashboard (mirrors web home, 24h heatmap)",
    )
    sp.add_argument("--category")
    sp.add_argument("--group")
    sp.add_argument("--tag")
    sp.add_argument("--state", help="filter to one state: BUSY/OCCUPIED/IDLE_R/FREE/UNREACH")
    sp.add_argument("-q", dest="q", help="match hostname or ssh_target substring")
    sp.add_argument(
        "--sort",
        choices=_SORT_KEYS,
        help="sort key (default: abnormal-last + state priority + hostname)",
    )
    sp.add_argument("--no-color", action="store_true", help="disable ANSI colors")
    sp.add_argument("--no-heat", action="store_true", help="hide right-most heatbar")
    sp.add_argument("--json", action="store_true", help="emit JSON instead of a table")
    sp.set_defaults(func=cmd_dashboard)

    sp = sub.add_parser("prune", parents=[common])
    sp.add_argument("--now", help="epoch seconds (override for tests)")
    sp.set_defaults(func=cmd_prune)

    sp = sub.add_parser(
        "sample-now", parents=[common], help="trigger one sample for a host (live SSH)"
    )
    sp.add_argument("host", help="ssh_target like root@1.2.3.4 or numeric host id")
    sp.set_defaults(func=cmd_sample_now)

    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
